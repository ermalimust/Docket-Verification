"""Recount the service comparisons from released observations, offline.

The counterfactuals use a fixed 20-height horizon. They do not copy times
from the measured runs to another schedule. Times are first ingress reads.
"""
import base64
import gzip
import hashlib
import json
from collections import Counter
from itertools import permutations
from pathlib import Path
from statistics import median

from service_bounds import path, require

ROOT = Path(__file__).resolve().parent


def load(name, digest=None):
    data = (ROOT / name).read_bytes()
    if digest is not None:
        require(hashlib.sha256(data).hexdigest() == digest, name)
    return json.loads(gzip.decompress(data))


def runs(directory):
    return (json.loads(line) for line in (ROOT / directory / "runs.ndjson").read_bytes().splitlines())


def observations(record):
    cell, response = record["cell"], record["Response"]
    rate = cell["rate"]
    require(len(response) == rate * cell["seconds"], "scheduled requests")
    seen = {}
    for block in record["Blocks"]:
        us = block["Us"]
        if us < 0:
            continue
        for index in block["Users"] or []:
            require(0 <= index < len(response) and index not in seen, "request order")
            require(0 <= response[index][0] <= us, "read before dispatch")
            seen[index] = us
    delay = sorted(us - response[i][0] for i, us in seen.items())
    stats = {
        "scheduled": len(response),
        "ack": sum(t >= 0 and code == 0 for t, _, code in response),
        "ack_unread": sum(t >= 0 and code == 0 and i not in seen
                          for i, (t, _, code) in enumerate(response)),
        "read": len(seen),
        "deadline": sum(us - i * 1_000_000 // rate <= 2_000_000 for i, us in seen.items()),
    }
    return seen, stats, delay[(99 * len(delay) + 99) // 100 - 1]


def stops():
    groups, skipped = {}, []
    names = {"single": "Single", "joint": "Quorum", "conflict": "Split"}
    for suite in ("loaded", "medium", "large"):
        directory = "data/" + suite
        for row in runs(directory):
            cell = row["cell"]
            if cell["case"] not in names:
                continue
            key = str(cell["n"]) + "_" + names[cell["case"]]
            if row["status"] != "ok":
                skipped.append(key)
                continue
            record = load(directory + "/" + row["file"], row["sha256"])
            require(record["cell"] == cell, "stop metadata")
            _, counts, _ = observations(record)
            group = groups.setdefault(key, Counter())
            group.update(counts)
            group["runs"] += 1
    total = sum(groups.values(), Counter())
    require(skipped == ["16_Quorum"], "incomplete primary record")
    require(total == dict(runs=25, scheduled=430080, ack=403156, ack_unread=1728,
                          read=401428, deadline=335606), "request populations")
    return dict(groups=groups, total=total, incomplete=skipped)


def creators(weights):
    return [word[-1] - 1 for word in path(weights, 20, lambda *_: True)]


def settlement(work):
    return [16 + 48 * units // max(3, sum(work)) for units in work]


def signal():
    """All members sign and the first period uses equal weights in all four cases."""
    examples = []
    for i in range(4):
        units = [2] * 4
        units[i] = 6
        weights = settlement(units)
        order = creators(weights)
        counts = [order.count(j) for j in range(4)]
        require(counts[i] == 7 and counts[:i] + counts[i + 1:] == [5, 4, 4],
                "beneficiary rotation")
        examples.append(dict(beneficiary_rank=i + 1, units=units, weights=weights, counts=counts))
    return examples


def size(obj):
    return len(json.dumps(obj, separators=(",", ":"), ensure_ascii=False).encode("utf8"))


def fixture(directory, group, expected, sizes):
    data = load(f"{directory}/input-{group}.json.gz", expected)
    genesis = json.loads(base64.b64decode(data["Genesis"]))
    ids = sorted(v["address"] for v in genesis["validators"])
    require(len(ids) == 4 and Counter(data["subjects"]) == Counter(ids + [ids[-1]] * 2),
            "four-member split")
    subjects = []
    for i, encoded in enumerate(data["Inputs"]):
        raw = base64.b64decode(encoded, validate=True)
        item = json.loads(raw)
        require(json.dumps(item, separators=(",", ":"), ensure_ascii=False).encode("utf8") == raw,
                "exact serialization")
        require(item["amount"] == 2 and item["subject"] == data["subjects"][i % 6], "claim")
        subjects.append(ids.index(item["subject"]))
        task = size(item["task"])
        sig = item.pop("signature")
        require(len(base64.b64decode(sig, validate=True)) == 64, "signature encoding")
        rest = size(item)
        sizes[(len(raw), task, rest - task, len(raw) - rest)] += 1
    return ids, subjects


def fourth(sequence, member):
    return [i for i, value in enumerate(sequence, 1) if value == member][3]


def pair_member(record, ids, subjects, mode):
    seen, stats, p99 = observations(record)
    blocks = {b["Height"]: b for b in record["Blocks"]}
    in_window = [b for b in blocks.values() if 0 <= b["Us"] <= 32_000_000]
    require(all(b["Round"] == 0 and b["Author"] == b["Wire"]["header"]["proposer_address"]
                for b in in_window), "round or creator")
    require(all(0 <= blocks[i]["Us"] <= 32_000_000 for i in range(20, 41)), "period span")
    order = [ids.index(blocks[h]["Author"]) for h in range(21, 41)]
    require(all(blocks[h]["Users"] for h in range(21, 41)), "empty block in fixed period")
    subject_ids = [i for i in range(stats["scheduled"]) if subjects[i] == 3]
    summary = dict(blocks=len(in_window),
                   created=sum(b["Author"] == ids[3] for b in in_window),
                   credited_scheduled=len(subject_ids),
                   credited_read=sum(i in seen and seen[i] <= 32_000_000 for i in subject_ids),
                   p99_us=p99, slots=order.count(3),
                   fourth_position=fourth(order, 3), fourth_us=blocks[20 + fourth(order, 3)]["Us"])
    if mode == "rr":
        require(order == list(range(4)) * 5, "RR at heights 21 through 40")
    if mode == "work":
        work = [0] * 4
        for height in range(1, 21):
            for i in blocks[height]["Users"] or []:
                work[subjects[i]] += 2
        weights = settlement(work)
        require(creators(weights) == order, "reconstructed Work period")
        summary["weights"] = weights
    return summary


def comparisons():
    fixed = creators([24, 24, 24, 40])
    high, initial = {768: {}, 1024: {}}, {}
    sizes = Counter()
    fixture_count = 0
    for dirname in ("data/compare", "data/curve", "high_rr/data/rrfirst", "high_rr/data/rrsecond"):
        inputs = {}
        for row in runs(dirname):
            group = row["group"]
            if group not in inputs:
                inputs[group] = (fixture(dirname, group, row["fixture"], sizes), row["fixture"])
                fixture_count += 1
            (ids, subjects), digest = inputs[group]
            require(row["fixture"] == digest, "input pair")
            if dirname == "data/curve":
                continue  # these lists contribute to the byte check only
            cell = row["cell"]
            mode = cell["tag"].rstrip("0123456789")
            if mode not in ("work", "rr", "stock"):
                continue
            record = load(dirname + "/" + row["file"], row["sha256"])
            require(record["cell"] == cell and cell["seconds"] == 32, "trial identity")
            summary = pair_member(record, ids, subjects, mode)
            if dirname == "data/compare":
                item = initial.setdefault(mode, Counter())
                for name in ("blocks", "created", "credited_scheduled", "credited_read"):
                    item[name] += summary[name]
            else:
                key = group + 4 * int(dirname.endswith("rrsecond"))
                pair = high[cell["rate"]].setdefault(key, {})
                require(mode not in pair, "duplicate arm")
                pair[mode] = summary
    require(fixture_count == 14 and sizes == {(727, 269, 355, 103): 393216}, "byte breakdown")
    layout = dict(lists=fixture_count, entries=sum(sizes.values()))
    layout.update(zip(("input", "task", "other", "signature_field"), next(iter(sizes)), strict=True))
    for mode, created, read in (("work", 114, 32164), ("rr", 79, 32204), ("stock", 99, 32353)):
        v = initial[mode]
        require((v["created"], v["credited_scheduled"], v["credited_read"]) == (created, 32772, read),
                "creator versus subject at 512/s")
        require(v["blocks"] == {"work": 322, "rr": 316, "stock": 393}[mode],
                "total blocks at 512/s")

    for rate, pairs in high.items():
        require(sorted(pairs) == list(range(1, 9)), "eight paired groups")
        lead, delta = [], []
        moved = Counter()
        for index in range(1, 9):
            w, r = pairs[index]["work"], pairs[index]["rr"]
            delta.append(w["p99_us"] - r["p99_us"])
            lead.append(r["fourth_us"] - w["fourth_us"])
            require((w["fourth_position"], r["fourth_position"], fourth(fixed, 3)) == (10, 16, 10),
                    "fourth position")
            for perm in permutations(range(4)):
                worker = perm.index(3)
                order = creators([w["weights"][i] for i in perm])
                rr = list(range(4)) * 5
                require(order.count(worker) == w["slots"] and fourth(order, worker) == 10, "rank")
                moved[fourth(rr, worker) - fourth(order, worker)] += 1
        sums = {policy: sum(p[policy]["slots"] for p in pairs.values()) for policy in ("work", "rr")}
        sums["fixed_replay"] = len(pairs) * fixed.count(3)
        require(sums == {"work": 59, "rr": 40, "fixed_replay": 56}, "fixed period")
        require(moved == dict.fromkeys(range(3, 7), 48), "permutation grid")
        for pair in pairs.values():
            first = pair["work"]
            extra = first["weights"] == [23, 23, 23, 40]
            require(first["slots"] == 7 + int(extra), "settled count versus fixed replay")
        require(len(lead) == len(delta) == 8, "group count")
        require(median(lead) == {768: 2375930.5, 1024: 3773629.5}[rate],
                "fourth block lead from injection start")
        require(min(lead) > 0, "fourth from injection start")
        batches = [median(delta[:4]), median(delta[4:])]
        loo = [median(delta[:i] + delta[i+1:]) for i in range(8)]
        if rate == 1024:
            require(batches == [-171980.5, 147191.5], "paired batches in microseconds")
        high[rate] = dict(pairs=pairs, heights_21_40=sums, lead_by_rank=moved,
                          fourth_lead_from_start_us=median(lead), p99_median_delta_us=median(delta),
                          p99_delta_by_batch_us=batches, leave_one_out_us=[min(loo), max(loo)])
    return dict(initial_512=initial, high=high, encoded_bytes=layout)


def report():
    return dict(analytical=signal(), primary_stops=stops(), comparisons=comparisons())


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, sort_keys=True))
