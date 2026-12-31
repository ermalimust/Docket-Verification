"""Reproduce the seven-member schedules (S7.2) and the 32 s comparison (S12).

Python 3.11+, standard library only. Run from any directory. The default
prints a compact comparison. Use --json for all ranks, groups and counts.
"""
import argparse
import base64
import csv
import gzip
import hashlib
import json
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parent
SECOND = 1_000_000
ARMS = ("Work", "Stock", "Carousel")


def check(ok, what):
    if not ok:
        raise ValueError(what)


def play(c, worker, stopped=()):
    """Algorithm 1, starting at reset. Indices are zero-based internally."""
    weights = [16] * 7
    weights[worker] += 16 * c
    score = [0] * 7
    blocks = []
    for height in range(1, 21):
        eligible = set(range(7))
        path = []
        while eligible:
            score = [z + w for z, w in zip(score, weights)]
            i = min(eligible, key=lambda j: (-score[j], j))
            score[i] -= sum(weights)
            path.append(i)
            eligible.remove(i)
            if i not in stopped:
                break
        check(path[-1] not in stopped and sum(score) == 0, "invalid charged path")
        blocks.append(path)
        if c == 3 and not stopped and height in (10, 20):
            check(not any(score), "ten-turn cycle did not reset")
    return blocks


def spacing():
    """Relax the port's round-zero selector to any author except the last two.

    Every actual retry-free path belongs to this larger set. Its maximum
    bounds the port from above, without claiming that the port attains it.
    """
    states = {(None, None): 0}
    maxima = []
    for length in range(1, 23):
        following = {}
        for (a, b), count in states.items():
            for author in range(7):
                if author not in (a, b):
                    key = b, author
                    following[key] = max(following.get(key, -1), count + (author == 0))
        states = following
        maxima.append(max(states.values()))
        check(maxima[-1] == (length + 2) // 3, "spacing recurrence")
    return {"upper_bound_20": maxima[19], "eighth_position_lower_bound": maxima.index(8) + 1}


def schedules():
    out = {}
    for c in (2, 3):
        wins = []
        for w in range(7):
            positions = [i for i, path in enumerate(play(c, w), 1) if path[-1] == w]
            wins.append(positions)
        retries = [len(path) - 1 for path in play(c, 0, (0, 1))]
        check(len({tuple(row) for row in wins}) == 1, "worker rank dependence")
        check(sum(retries) == {2: 15, 3: 19}[c], "stopped-member schedule")
        out[str(c)] = dict(positions=wins, retry_count=retries)
    check(out["3"]["positions"][0] == [1, 4, 7, 10, 11, 14, 17, 20], "full award")
    check(len(out["2"]["positions"][0]) == 7, "smaller award")
    return out


def read_capture(path, fingerprint):
    with path.open("rb") as stream:
        check(hashlib.file_digest(stream, "sha256").hexdigest() == fingerprint, path.name)
    with gzip.open(path, "rb") as stream:
        return json.load(stream)


def count_window(start, rate, count, reads):
    """Select scheduled requests in [start,end). Keep the full two-second deadline."""
    end = start + 32 * SECOND
    planned = seen = timely = all_timely = 0
    for i in range(count):
        release = i * SECOND // rate
        read = reads.get(i)
        in_window = start <= release < end
        planned += in_window
        if read is None:
            continue
        on_time = read <= release + 2 * SECOND
        all_timely += on_time
        if in_window:
            seen += 1
            timely += on_time
    return dict(fixed_planned=planned, fixed_seen=seen, fixed_within2=timely,
                injection_within2=all_timely)


def trial(row, directory, ids, order, fixture, expected_retries):
    tag, rate = row["arm"], int(row["rate"])
    index = int(row["order"])
    check(1 <= index <= 3, "bad execution order")
    spec = order[index - 1]
    check(spec["tag"] == tag.lower() and spec["rate"] == rate and
          spec["seconds"] == 144 and spec["n"] == 7, "unexpected experiment")
    records = (directory / "runs.ndjson").read_bytes().splitlines()
    receipt = json.loads(records[index - 1])
    name = f"1-{index}-{tag.lower()}.json.gz"
    check(receipt["file"] == name and receipt["fixture"] == fixture and
          receipt["status"] == "ok" and receipt["cell"] == spec, name)
    trace = read_capture(directory / name, receipt["sha256"])
    blocks = trace["Blocks"]
    check(trace["cell"] == spec and len(blocks) >= 40 and
          len(trace["Response"]) == 144 * rate, "partial trial")
    live = sorted(ids)[2:]
    meta = trace["meta"]
    for who in sorted(ids)[:2]:
        cut = meta["cuts"][str(ids.index(who))]
        check(cut["height"] == 20 and cut["block"] == blocks[19]["Hash"] and
              cut["pvHeight"] <= 20 and cut["exit"] == [-9] * (2 if tag == "Work" else 3),
              "crash boundary")
    reads = {}
    for h, block in enumerate(blocks, 1):
        check(block["Height"] == h, "height gap")
        if h > 20:
            voters = sorted(v["validator_address"] for v in block["Signatures"]
                            if v["block_id_flag"] == 2)
            check(block["Author"] in live and voters == live, "survivor set")
        if block["Us"] >= 0:
            for i in block["Users"]:
                check(0 <= i < 144 * rate and i not in reads, "invalid request ID")
                reads[i] = block["Us"]

    rounds = [v["Round"] for v in blocks[20:40]]
    check(rounds == list(map(int, row["round_sequence"].split())), "round sequence")
    if tag == "Work":
        check(rounds == expected_retries, "Work does not match the charged schedule")
    elif tag == "Stock":
        check(sum(rounds) == 9 and sum(v > 0 for v in rounds) == 6, "Stock retries")
    else:
        check(rounds[0] in (0, 1) and not any(rounds[1:]), "Carousel retries")
        for h in range(21, 41):
            views = [v for view in meta["views"] for v in view if v["h"] == h and v["r"] == 0]
            check(len(views) == 5 and len({v["leader"] for v in views}) == 1, "local views")
            if h > 21:
                check(all(v["endorsers"] == [2, 3, 4, 5, 6] and v["leader"] >= 2
                          for v in views), "post-crash endorsers")

    start = blocks[19]["Us"]
    end = start + 32 * SECOND
    check(0 <= start < blocks[39]["Us"] <= 144 * SECOND and end <= 144 * SECOND,
          "incomplete measurement window")
    values = count_window(start, rate, len(trace["Response"]), reads)
    values.update(fixed_begin_us=start, fixed_end_us=end,
                  fixed_blocks=sum(start < v["Us"] <= end for v in blocks),
                  rounds=sum(rounds), late=sum(v > 0 for v in rounds))
    check(values["fixed_planned"] == rate * 32, "request denominator")
    for field, actual in values.items():
        check(actual == int(row[field]), f"{directory.name}/{tag}: mismatch in {field}")
    return dict(group=directory.name, arm=tag, rate=rate,
                seconds=(blocks[39]["Us"] - start) / SECOND, **values)


def audit(root):
    calc = schedules()
    plan = json.loads((root / "protocol.json").read_bytes())["order"]
    with (root / "results/trials.csv").open(encoding="utf-8", newline="") as stream:
        table = list(csv.DictReader(stream))
    check(len(table) == 18, "expected six triplets")
    observations = []
    medians = {}
    for rate, prefix in ((128, "low"), (512, "high")):
        for rep in range(1, 4):
            group = f"{prefix}{rep}"
            directory = root / "data" / group
            fixture = json.loads((directory / "runs.ndjson").read_bytes().splitlines()[0])["fixture"]
            data = read_capture(directory / "input-1.json.gz", fixture)
            genesis = json.loads(base64.b64decode(data["Genesis"]))
            ids = [v["address"] for v in genesis["validators"]]
            check(len(ids) == len(set(ids)) == 7 and data["subjects"] == [min(ids)], "fixture")
            del data
            runs = [t for t in table if t["group"] == group and int(t["rate"]) == rate]
            check(len(runs) == 3 and {v["arm"] for v in runs} == set(ARMS), "matching")
            by_arm = {t["arm"]: trial(t, directory, ids, plan[group][0], fixture,
                                     calc["3"]["retry_count"]) for t in runs}
            w, s, c = [by_arm[k] for k in ARMS]
            check(c["seconds"] < s["seconds"] < w["seconds"], "elapsed order")
            for field in ("fixed_within2", "fixed_blocks", "injection_within2"):
                check(c[field] > s[field] > w[field], field)
            observations.extend([w, s, c])
        medians[str(rate)] = {
            tag: median(v["fixed_within2"] for v in observations
                        if v["arm"] == tag and v["rate"] == rate) for tag in ARMS
        }
    check(sum(v["rounds"] for v in observations if v["arm"] == "Carousel") == 2,
          "Carousel first-height misses")
    return dict(calculation=calc, carousel_spacing=spacing(),
                observations=observations, median_within2=medians)


def display(result):
    print("S7.2 | Seven members, E=20, b=1, rho=16. Calculations, not elapsed times.")
    for key, cell in result["calculation"].items():
        positions = cell["positions"][0]
        print(f"Work c={key}, all seven worker ranks: {len(positions)} blocks at {positions}")
        print(f"  With ranks 1 and 2 absent and all credit on rank 1: {sum(cell['retry_count'])} misses")
    limits = result["carousel_spacing"]
    print("Carousel, round-zero spacing: at most", limits["upper_bound_20"],
          "of 20; eighth block no earlier than position", limits["eighth_position_lower_bound"])
    print("\nS12 | Scheduled in 32 s from first read of block 20, read within 2 s of release")
    print("Offer   Rule      Group 1  Group 2  Group 3  Median  Per-run denominator")
    for rate, med in result["median_within2"].items():
        for arm in ARMS:
            rows = [v for v in result["observations"] if v["rate"] == int(rate) and v["arm"] == arm]
            cells = "".join(f"{v['fixed_within2']:9,d}" for v in rows)
            print(f"{rate:>5}   {arm:<8} {cells} {med[arm]:7,d} {int(rate) * 32:12,d}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="emit all 18 checked rows")
    args = parser.parse_args()
    result = audit(ROOT)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        display(result)
