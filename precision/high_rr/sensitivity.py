"""Recount Table VI and check the scope of the comparisons in S5.2 and S8.
From a public checkout use python -B precision/high_rr/sensitivity.py.
Python 3.11+, standard library. Optional positional argument: precision/
directory. Use --out with a new JSON path, or redirect stdout. The 32
additional networks are separate from the original study. Keep incomplete
dispatches in the main comparison. A pair shares one offer, group and deployment.
"""

import argparse
import base64
import csv
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path
from statistics import median

CUTS = (16, 24, 28, 32)
US = 1_000_000


def require(condition, why):
    if not condition:
        raise ValueError(why)


def load(path):
    return json.loads(
        gzip.decompress(path.read_bytes()) if path.suffix == ".gz" else path.read_bytes()
    )


def quantile(values):
    # ceil(0.99 n)-th observation, in microseconds
    return sorted(values)[(99 * len(values) - 1) // 100]


def summary(a):
    return dict(
        values=a,
        median=median(a),
        min=min(a),
        max=max(a),
        up=sum(x > 0 for x in a),
        tie=a.count(0),
        down=sum(x < 0 for x in a),
    )


def parse(run, fixture, fup=False):
    cell = run["cell"]
    n = cell["rate"] * 32
    require(
        cell["case"] == "clean"
        and cell["n"] == 4
        and cell["seconds"] == 32
        and len(run["Response"]) == n,
        "runs",
    )
    val = json.loads(base64.b64decode(fixture["Genesis"]))["validators"]
    addresses = [v["address"] for v in val]
    fav = max(addresses)
    require(
        len(set(addresses)) == len(val) == 4 and all(int(v["power"]) == 1 for v in val),
        "equal voters",
    )
    require(Counter(fixture["subjects"]) == Counter(addresses + [fav, fav]), "workload")
    require(fixture["rep"] == cell["rep"] and len(fixture["Inputs"]) >= n, "fixture identity")
    require(cell["period"] == 20 and cell["budget"] == 3 and cell["profile"] == "mixed", "policy")
    digest = hashlib.sha256(
        b"".join(base64.b64decode(z) for z in fixture["Inputs"][:n])
    ).hexdigest()
    require(digest == run["Digest"], "scheduled input")
    obs = {}
    blocks = []
    last = -1
    for h, b in enumerate(run["Blocks"], 1):
        t = b["Us"]
        require(
            h == b["Height"] and b["Author"] == b["Wire"]["header"]["proposer_address"], "header"
        )
        require((run["First"] < h <= run["LastSeen"]) == (t >= 0), "interval")
        if t < 0:
            continue
        require(b["Author"] in addresses and last <= t <= 57 * US, "author and read order")
        last = t
        for k in b["Users"]:
            require(k not in obs and 0 <= k < n, "unique observation")
            obs[k] = t
        if t <= 32 * US:
            require(b["Round"] == 0, "decision round")
            blocks.append((t, b["Author"] == fav, len(b["Users"]), h, b["Bytes"]))
    delays = {}
    planned = {}
    unsent = []
    for i, (sent, ack, code) in enumerate(run["Response"]):
        due = i * US // cell["rate"]
        if code == -3:
            require(sent == ack == -1 and i not in obs, "unsent")
            unsent.append(i)
            continue
        require(
            code == 0 and i in obs and due <= sent <= obs[i] and sent < 32 * US and ack >= sent,
            "acknowledged",
        )
        delays[i] = obs[i] - sent
        planned[i] = obs[i] - due
    require(len(obs) == n - len(unsent) and max(planned.values()) <= 2 * US, "two seconds")
    bycut = [sum(own and t <= end * US for t, own, _, _, _ in blocks) for end in CUTS]
    post = [own for _, own, _, h, _ in blocks if 21 <= h <= 40]
    if fup:
        require(len(post) == 20 and all(0 <= b[0] for b in blocks), "complete second period")
    counts = dict(
        first=run["First"],
        creator=bycut,
        all_blocks=len(blocks),
        others=len(blocks) - bycut[-1],
        creator_nonempty=sum(own and users > 0 for t, own, users, h, _ in blocks),
        creator_second_period=sum(post) if len(post) == 20 else None,
        reads=sum(t <= 32 * US for t in obs.values()),
        unsent=len(unsent),
        p99_us=quantile(delays.values()),
        sched_p99_us=quantile(planned.values()),
        median_users=median(s[2] for s in blocks),
        median_bytes=median(s[4] for s in blocks),
        bytes_per_observed=sum(s[4] for s in blocks) / sum(s[2] for s in blocks),
    )
    if fup:
        period = [b for b in blocks if 21 <= b[3] <= 40]
        require(
            len(period) == 20 and all(v[2] > 0 for v in period), "first settled period is nonempty"
        )
        own = [v for v in period if v[1]]
        require(len(own) >= 4 and run["Blocks"][19]["Us"] >= 0, "fourth opportunity")
        counts["fourth_height"] = own[3][3]
        counts["fourth_us"] = own[3][0] - run["Blocks"][19]["Us"]
        longer = [v for v in blocks if 21 <= v[3] <= (60 if cell["rate"] == 768 else 40)]
        require(
            len(longer) == (40 if cell["rate"] == 768 else 20) and all(v[2] > 0 for v in longer),
            "common heights",
        )
        counts["creator_aligned"] = sum(v[1] for v in longer)
    return counts, delays


def contrast(pairs):
    def diff(fn):
        return [fn(p["work"]) - fn(p["base"]) for p in pairs]

    def delta(col):
        return diff(lambda arm: arm[col])

    def pooled(fn):
        return [sum(fn(p[arm]) for p in pairs) for arm in ["work", "base"]]

    def pool(col):
        return pooled(lambda s: s[col])

    cuts = {
        str(c): dict(
            counts=pooled(lambda s: s["creator"][i]),
            difference=summary(diff(lambda s: s["creator"][i])),
        )
        for i, c in enumerate(CUTS)
    }
    return dict(
        groups=len(pairs),
        creator=cuts,
        nonempty=pool("creator_nonempty"),
        nonempty_delta=summary(delta("creator_nonempty")),
        others=pool("others"),
        others_delta=summary(delta("others")),
        totals=pool("all_blocks"),
        read_counts=pool("reads"),
        read_delta_per_s=summary([v / 32 for v in delta("reads")]),
        p99_delta_us=summary(delta("p99_us")),
        sched_p99_delta_us=summary(delta("sched_p99_us")),
        paired_bytes_per_observed=summary(delta("bytes_per_observed")),
        pairs=pairs,
    )


def high_load(root):
    hr = root / "high_rr"
    with (hr / "runs.csv").open(encoding="utf-8") as f:
        listed = list(csv.DictReader(f))
    registered = {(int(x["rate"]), int(x["group"]), x["mode"]): x for x in listed}
    require(len(listed) == len(registered) == 32, "32 unique rows")
    sets = {768: [], 1024: []}
    for batch, jobs in load(hr / "protocol.json")["order"].items():
        folder = hr / "data" / batch
        inputs, records = validate_plan(folder, 4, 4)
        require(jobs == load(folder / "plan.json")["plan"], "fixed order")
        for i, group in enumerate(jobs, 1):
            fx = inputs[i]
            for rate in sets:
                group_id = group[0]["rep"]
                results = {}
                ids = {}
                for position, c in enumerate(group, 1):
                    if c["rate"] != rate:
                        continue
                    rec = records[(i - 1) * 4 + position - 1]
                    raw = load(folder / rec["file"])
                    q = registered[(rate, group_id, c["mode"])]
                    require(
                        raw["cell"] == rec["cell"] == c
                        and q["status"] == "ok"
                        and q["batch"] == batch
                        and int(q["index"]) == rec["index"]
                        and c["mode"] in ("rr", "work")
                        and c["arm"] == "T"
                        and raw["Digest"] == q["input"],
                        "planned and captured",
                    )
                    key = "work" if c["mode"] == "work" else "base"
                    require(key not in results, "duplicate arm")
                    s, x = parse(raw, fx, True)
                    for a, b in [
                        ("unsent", "unsent"),
                        ("reads", "reads"),
                        ("all_blocks", "total"),
                        ("creator_nonempty", "created_with_users"),
                    ]:
                        require(s[a] == int(q[b]), (a, rate, group_id))
                    require(
                        s["creator"][-1] == int(q["created"])
                        and s["p99_us"] == round(1000 * float(q["p99_ms"])),
                        "creator and p99",
                    )
                    results[key] = s
                    ids[key] = x
                require(set(ids) == {"work", "base"}, "two arms required")
                common = ids["work"].keys() & ids["base"].keys()
                p99 = [quantile([ids[t][u] for u in common]) for t in ["work", "base"]]
                sets[rate].append(
                    dict(
                        group=group_id,
                        first=next(c["mode"] for c in group if c["rate"] == rate),
                        common=len(common),
                        common_difference_us=p99[0] - p99[1],
                        **results,
                    )
                )
    out = {}
    for rate, pairs in sets.items():
        pairs.sort(key=lambda p: p["group"])
        require([p["group"] for p in pairs] == list(range(1, 9)), "groups")
        report = contrast(pairs)
        report["heights_21_40"] = [
            sum(p[k]["creator_second_period"] for p in pairs) for k in ["work", "base"]
        ]
        report["first_height_counts"] = dict(
            sorted(Counter(str(p[k]["first"]) for p in pairs for k in ["work", "base"]).items())
        )
        report["common_delta_us"] = summary([p["common_difference_us"] for p in pairs])
        report["common_N"] = sum(p["common"] for p in pairs)
        report["fourth_delta_us"] = summary(
            [p["work"]["fourth_us"] - p["base"]["fourth_us"] for p in pairs]
        )
        report["fourth_height"] = [
            sorted({p[k]["fourth_height"] for p in pairs}) for k in ("work", "base")
        ]
        report["fourth_us"] = [
            summary([p[k]["fourth_us"] for p in pairs]) for k in ("work", "base")
        ]
        report["creator_aligned"] = [
            sum(p[k]["creator_aligned"] for p in pairs) for k in ("work", "base")
        ]
        complete = [p for p in pairs if all(p[t]["unsent"] == 0 for t in ["work", "base"])]
        report["both_fully_dispatched"] = [p["group"] for p in complete]
        report["fully_dispatched_p99_delta_us"] = summary(
            [p["work"]["p99_us"] - p["base"]["p99_us"] for p in complete]
        )
        report["order_p99_delta_us"] = {
            k: summary(
                [p["work"]["p99_us"] - p["base"]["p99_us"] for p in pairs if p["first"] == k]
            )
            for k in ["work", "rr"]
        }
        out[str(rate)] = report
    return out


def validate_plan(folder, groups, width):
    """Check identity, position and digest before interpreting an observation."""
    schedule = load(folder / "plan.json")["plan"]
    records = [json.loads(line) for line in (folder / "runs.ndjson").read_bytes().splitlines()]
    require(
        len(schedule) == groups
        and all(len(row) == width for row in schedule)
        and len(records) == groups * width,
        "planned groups",
    )
    fixtures = {}
    for i, plan in enumerate(schedule, 1):
        file = folder / f"input-{i}.json.gz"
        fixtures[i] = load(file)
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        for j, cell in enumerate(plan, 1):
            idx = (i - 1) * width + j
            row = records[idx - 1]
            name = f"{i}-{j}-{cell['tag']}.json.gz"
            require(
                row["cell"] == cell
                and row["index"] == idx
                and row["group"] == i
                and row["file"] == name
                and Path(name).name == name,
                "group and order",
            )
            require(
                row["fixture"] == digest
                and row["status"] == "ok"
                and hashlib.sha256((folder / name).read_bytes()).hexdigest() == row["sha256"],
                "input or capture digest: " + name,
            )
    return fixtures, records


def original(root):
    out = {}
    for cohort, offers, groups in [("compare", [512], 4), ("curve", [128, 256, 768, 1024], 2)]:
        folder = root / "data" / cohort
        parsed = {}
        inputs, records = validate_plan(folder, groups, 7 if cohort == "compare" else 8)
        policies = {
            "stock": ("P", "work"),
            "app": ("A", "work"),
            "work": ("T", "work"),
            "rr": ("T", "rr"),
            "history": ("T", "history"),
            "recent": ("T", "recent"),
            "full": ("T", "work"),
        }
        for row in records:
            g = row["group"]
            capture = load(folder / row["file"])
            cfg = capture["cell"]
            policy = cfg["tag"].rstrip("0123456789")
            key = (cfg["rate"], g, policy)
            require(
                cfg == row["cell"]
                and cfg["rep"] == g
                and key not in parsed
                and (cfg["arm"], cfg["mode"]) == policies[policy]
                and cfg["verbose"] == (policy == "full"),
                "primary condition",
            )
            parsed[key] = parse(capture, inputs[g])[0]
        labels = policies if cohort == "compare" else ("work", "stock")
        require(
            set(parsed) == {(r, g, label) for r in offers for g in inputs for label in labels},
            "complete primary grid",
        )
        for rate in offers:
            for base in ["stock", "app", "rr", "history", "recent"] if rate == 512 else ["stock"]:
                pairs = [
                    dict(group=g, work=parsed[rate, g, "work"], base=parsed[rate, g, base])
                    for g in range(1, groups + 1)
                ]
                out[str(rate) + "_" + base] = contrast(pairs)
    return out


def auxiliary_checks(root):
    """The same claim payload enters both arms. Count field bytes including delimiter."""
    fixtures = [
        x
        for sub in ("high_rr/data", "data/compare", "data/curve")
        for x in (root / sub).rglob("input-*.json.gz")
    ]
    require(len(fixtures) == 14, "eight additional and six primary input lists")
    checked = 0
    for file in fixtures:
        for item in load(file)["Inputs"]:
            msg = base64.b64decode(item, validate=True)
            field = msg.split(b',"signature":"')
            require(len(field) == 2 and field[1][-2:] == b'"}', "last JSON field")
            sig = field[1][:-2]
            require(
                (
                    len(msg),
                    len(msg) - len(field[0]) - 1,
                    len(sig),
                    len(base64.b64decode(sig, validate=True)),
                )
                == (727, 103, 88, 64),
                "request and signature sizes",
            )
            checked += 1
    require(checked == 393216, "signed input count")
    # Section S7.1, round zero only. Exhaust all four possible tie ranks of the beneficiary.
    for beneficiary in range(4):
        counts = [0] * 4
        for period in range(1, 501):
            previous = [8 * (i == beneficiary and period == 2) for i in range(4)]
            weights = [16 + 48 * u // max(3, sum(previous)) for u in previous]
            priorities = [0] * 4
            for _ in range(20):
                priorities = [x + y for x, y in zip(priorities, weights)]
                i = priorities.index(max(priorities))
                counts[i] += 1
                priorities[i] -= sum(weights)
        require(
            counts == [2506 if i == beneficiary else 2498 for i in range(4)],
            "10,000-height calculation",
        )
    return dict(
        entries_checked=checked,
        input_lists=len(fixtures),
        input_size=727,
        json_field_size=103,
        base64_chars=88,
        signature_bytes=64,
        single_award=[2506, 2498, 2498, 2498],
        tie_ranks_checked=4,
    )


def report(root):
    return dict(
        arms=["Work", "comparator"],
        difference="Work minus comparator",
        unit="one matched group at one offer on one allocation",
        status="Exploratory sensitivity analysis. Repeated cutoffs reuse blocks. Selection on dispatch can bias results.",
        additional_rr=high_load(root),
        primary=original(root),
        application=auxiliary_checks(root),
    )


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("precision", nargs="?", type=Path, default=Path(__file__).resolve().parents[1])
    a.add_argument("--out", type=Path)
    options = a.parse_args()
    text = json.dumps(report(options.precision), indent=2, allow_nan=False) + "\n"
    if options.out:
        with options.out.open("x", encoding="utf8", newline="\n") as f:
            f.write(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
