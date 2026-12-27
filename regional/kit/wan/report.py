"""Build a deterministic, read-only summary after full verification."""

import argparse
import base64
import csv
import io
import json
from collections import defaultdict
from math import ceil
from pathlib import Path
from statistics import median

from build import check, read, sha
from design import lines
from fleet import ROLES
from verify import audit_folder, exported


def series(values):
    x = [v for v in values if v is not None]
    if not x:
        return dict(n=0, median=None, minimum=None, maximum=None)
    return dict(n=len(x), median=round(median(x), 6), minimum=min(x), maximum=max(x))


def summation(rows, fields):
    return {k: sum(row[k] for row in rows) for k in fields.split()}


def readiness(root, logs):
    samples = defaultdict(list)
    for row in logs:
        tr = exported(root / "transport" / row["file"], row["trace"])
        for i, replies in enumerate(tr["ready"]["ready"]):
            for dest, seq in replies.items():
                samples[i, int(dest)].append(seq)
    table = []
    for (i, j), sets in sorted(samples.items()):
        cold = [s[0] for s in sets]
        warm = sorted(us for s in sets for us in s[1:])
        check(bool(warm), "missing warm samples")
        table.append(
            dict(
                channel="load-rpc" if i == 4 else "T-proof",
                source=ROLES[i],
                destination=ROLES[j],
                cells=len(sets),
                first_median_ms=round(median(cold) / 1000, 4),
                warm_samples=len(warm),
                warm_median_ms=round(median(warm) / 1000, 4),
                warm_p95_ms=warm[ceil(0.95 * len(warm)) - 1] / 1000,
                warm_max_ms=max(warm) / 1000,
            )
        )
    return table


def timed_summary(logs):
    groups = defaultdict(dict)
    fields = (
        "planned sent ok unissued rejected unknown unknown_seen by observed after_window "
        "ok_missing ok_waiting queries_failed comparisons matches late_rounds"
    )
    rates = []
    pairs = []
    for entry in logs:
        row = entry["stats"]
        arm, rate, rep = (entry[k] for k in ("arm", "rate", "rep"))
        check(
            row["planned"] == row["unissued"] + row["sent"]
            and row["sent"] == row["ok"] + row["unknown"] + row["rejected"]
            and row["observed"] == row["by"] + row["after_window"]
            and row["observed"] == row["ok"] - row["ok_missing"] + row["unknown_seen"]
            and 0 <= row["unknown_seen"] <= row["unknown"]
            and 0 <= row["ok_missing"] <= row["ok"],
            "transaction accounting",
        )
        check(rep not in groups[rate, arm], "duplicate trial")
        groups[rate, arm][rep] = {**row, **entry["transport"], "fixture": entry["fixture"]}
    for rate in sorted({r for r, a in groups}):
        for arm in "PADT":
            runs = groups[rate, arm]
            rows = list(runs.values())
            check(set(runs) == set(groups[rate, "P"]) and bool(rows), "unpaired trials")
            check(
                all(runs[i]["fixture"] == groups[rate, "P"][i]["fixture"] for i in runs),
                "unmatched fixture",
            )
            group = dict(
                rate=rate,
                arm=arm,
                runs=len(rows),
                complete=sum(v["observed"] == v["planned"] for v in rows),
            )
            group.update(summation(rows, fields))
            group.update(summation(rows, "pre_rpc_failed sender_rpc_failed collection_rpc_failed"))
            for key in (
                "dispatch_s",
                "observed_s",
                "p50_ms",
                "p95_ms",
                "p99_ms",
                "all_p99_ms",
                "scheduled_p99_ms",
                "dispatch_lag_ms",
                "ack_ms",
                "sender_cores",
                "load_link_cores",
                "v1_link_cores",
                "v1_val_cores",
                "v1_app_cores",
            ):
                x = series(v.get(key) for v in rows)
                group[key + "_median"] = x["median"]
                if key in ("observed_s", "p99_ms"):
                    group.update({key + "_" + k: x[k] for k in ("minimum", "maximum")})
            rates.append(group)
        for base, end in (("P", "A"), ("A", "D"), ("D", "T"), ("P", "T")):
            a = groups[rate, base]
            b = groups[rate, end]
            paired = dict(rate=rate, base=base, end=end, runs=len(a))
            for k in ("observed_s", "p99_ms", "all_p99_ms"):
                values = [
                    b[i][k] - a[i][k] if a[i][k] is not None and b[i][k] is not None else None
                    for i in sorted(a)
                ]
                paired.update({k + "_delta_" + m: v for m, v in series(values).items()})
            pairs.append(paired)
    return rates, pairs


def dispatch(rows, entry):
    """Audit the pinned sender's serial lanes, including every unsent suffix.

    A response timestamp at/after the cutoff shows the lane was still
    occupied. It cannot identify the layer responsible for that wait.
    """
    count = rows["Lanes"]
    rate = entry["rate"]
    sec = entry["seconds"]
    clock = rows["Response"]
    end = sec * 1_000_000
    check(count == 32 and len(clock) == sec * rate, "sender lane dimensions")
    blocked = prior = first_slot = after = missing_lanes = occupied_lanes = 0
    for lane in range(count):
        stream = clock[lane::count]
        issued = next((i for i, x in enumerate(stream) if x[2] == -3), len(stream))
        check(all(x == [-1, -1, -3] for x in stream[issued:]), "non-suffix skip")
        check(
            all(stream[i][0] >= stream[i - 1][1] for i in range(1, issued)),
            "overlap within a synchronous lane",
        )
        after += sum(item[1] >= end for item in stream[:issued])
        if issued == len(stream):
            continue
        skipped = len(stream) - issued
        missing_lanes += 1
        if not issued:
            first_slot += skipped
        elif stream[issued - 1][1] >= end:
            blocked += skipped
            occupied_lanes += 1
        else:
            prior += skipped
    stats = entry["stats"]
    check(first_slot + blocked + prior == stats["unissued"], "unissued lane total")
    check(0 <= occupied_lanes <= after <= count, "sender reply count")
    return dict(
        index=entry["index"],
        rep=entry["rep"],
        rate=rate,
        arm=entry["arm"],
        lane_count=count,
        per_lane_interval_ms=round(1000 * count / rate, 6),
        planned=stats["planned"],
        issued=stats["sent"],
        unissued=stats["unissued"],
        lanes_with_skips=missing_lanes,
        lanes_busy_with_skips=occupied_lanes,
        replies_at_or_after_end=after,
        unissued_after_late_reply=blocked,
        unissued_after_early_reply=prior,
        unissued_without_prior=first_slot,
        response_p99_ms=stats["ack_ms"],
        dispatch_lag_p99_ms=stats["dispatch_lag_ms"],
    )


def tails(row, entry):
    """Identify the observed block containing the per-run nearest-rank p99."""
    points = []
    clocks = row["Response"]
    blocks = row["Blocks"]
    for pos, block in enumerate(blocks):
        for index in block["Users"] or []:
            points.append((block["Us"] - clocks[index][0], pos, index))
    points.sort()
    check(len(points) == entry["stats"]["observed"], "observation count for tail")
    result = dict(
        index=entry["index"],
        rep=entry["rep"],
        rate=entry["rate"],
        arm=entry["arm"],
        observations=len(points),
        observed_ge_10s=sum(e[0] >= 10000000 for e in points),
    )
    if not points:
        check(entry["stats"]["p99_ms"] is None, "empty quantile")
        return result
    us, position, _ = points[ceil(0.99 * len(points)) - 1]
    block = blocks[position]
    check(us / 1000 == entry["stats"]["p99_ms"], "independent p99 from sender records")
    gap = block["Us"] - blocks[position - 1]["Us"] if position else None
    path = []
    if entry["arm"] == "T":
        path = json.loads(base64.b64decode(block["Path"], validate=True))["Path"]
    result.update(
        p99_ms=us / 1000,
        max_ms=points[-1][0] / 1000,
        height=block["Height"],
        observation_s=block["Us"] / 1e6,
        previous_observation_gap_ms=gap / 1000 if gap is not None else None,
        user_items_in_block=len(block["Users"]),
        block_bytes=block["Bytes"],
        observed_ge_10s_in_block=sum(e[1] == position and e[0] >= 10000000 for e in points),
        decided_round=block["Round"],
        creation_depth=len(path) if entry["arm"] == "T" else None,
        timeout_signers_last=len({v["Signer"] for v in path[-1]["Votes"]}) if path else None,
        commit_signers=sum(x["block_id_flag"] == 2 for x in block["Signatures"]),
    )
    return result


def recovery_summary(root, logs):
    table = []
    for row in logs:
        name = row["case"]
        raw = exported(root / "records" / row["file"], row["sha256"])
        item = dict(index=row["index"], case=name, repeat=row["rep"])
        for k in (
            "heights",
            "creation",
            "decision",
            "votes",
            "lock_resumed",
            "interrupted",
            "quarantined",
        ):
            item[k] = row["stats"][k]
        for k in (
            "signed",
            "paired",
            "proof_not_ready",
            "proof_caller_closed",
            "proof_dial",
            "proof_peer_dial",
            "proof_timeout",
            "proof_other",
            "rpc_failures",
        ):
            item[k] = row["transport"][k]
        actions = raw["actions"]
        key = {x["action"]: x for x in actions}
        if name == "rolling":
            item["returned_at"] = " ".join(f"v{x['peer'] + 1}@{x['voted']}" for x in raw["rolling"])
        if name in ("cohort-fast", "mixed-cohort"):
            item["stopped_together"] = len(key["all-stopped"]["sealed"])
            item["decided_before_return"] = key["decided-before-return"]["h"]
            item["proof_held_ms"] = (
                round(key["proof-released"]["at_ms"] - key["proof-held"]["at_ms"], 2)
                if "proof-held" in key
                else 0
            )
        if name in ("link-outage", "no-quorum"):
            item["held_ms"] = key["partition" if name == "link-outage" else name]["interval_ms"]
        table.append(item)
    return table


def contents(root, totals):
    plan = read(root / "plan.json")
    logs = lines(root / "records/runs.ndjson")
    summary = dict(
        mode=plan["mode"],
        suite=plan["suite"],
        controller=plan["controller"],
        target=plan["target"],
        plan_sha256=sha(root / "plan.json"),
        results_sha256=sha(root / "records/runs.ndjson"),
        totals=totals,
        paths=readiness(root, logs),
    )
    if plan["measurements"]:
        summary["loads"], summary["paired"] = timed_summary(logs)
        summary["dispatch"], summary["tails"] = [], []
        for v in logs:
            row = exported(root / "records" / v["file"], v["sha256"])
            summary["dispatch"].append(dispatch(row, v))
            summary["tails"].append(tails(row, v))
    else:
        summary["cases"] = recovery_summary(root, logs)
    return summary


def blobs(s):
    out = {"summary.json": (json.dumps(s, indent=2, sort_keys=True) + "\n").encode()}
    for name in ("loads", "paired", "dispatch", "tails", "paths", "cases"):
        if name not in s:
            continue
        rows = s[name]
        w = io.StringIO()
        cols = list(dict.fromkeys(k for x in rows for k in x))
        writer = csv.DictWriter(w, fieldnames=cols, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
        out[name + ".csv"] = w.getvalue().encode("utf-8-sig")
    return out


def report(root, cache, target, compare=False):
    check(not target.is_relative_to(root), "report must be separate from the evidence")
    check(compare or not target.exists(), "use a fresh output path")
    totals = audit_folder(root, cache, write=False)
    s = contents(root, totals)
    out = blobs(s)
    if compare:
        check(set(x.name for x in target.iterdir()) == set(out), "unexpected report files")
        for name, data in out.items():
            check((target / name).read_bytes() == data, "stale report " + name)
    else:
        target.mkdir(mode=0o700, parents=True)
        for name, data in out.items():
            with (target / name).open("xb") as f:
                f.write(data)
    print("Compared" if compare else "Saved", len(out), "report files", s["mode"], s["suite"])
    return s


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("--compare", action="store_true")
    p.add_argument("evidence", type=Path)
    p.add_argument("target", type=Path)
    a = p.parse_args()
    report(a.evidence.resolve(), a.cache.resolve(), a.target.resolve(), a.compare)
