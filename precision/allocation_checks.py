"""Recount address ranks, participation choices and serialized block bytes.

Python 3.11+ standard library. Run python -B precision/allocation_checks.py.
All addresses in the output are ascending ranks in that run's genesis. A block
is assigned to its creator. A request is assigned to its named work subject.
The latter can be included by any creator.
"""
import base64
import gzip
import hashlib
import json
from collections import Counter
from fractions import Fraction
from itertools import permutations
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FOLDERS = ("data/compare", "data/curve", "high_rr/data/rrfirst", "high_rr/data/rrsecond")
POLICIES = ("work", "rr", "history", "recent")
RANKS = (1, 2, 3, 4)
END_US = 32_000_000


def check(condition, message):
    if not condition:
        raise ValueError(message)


def capture(directory, name, digest):
    source = (directory / name).resolve()
    check(source.is_relative_to(directory.resolve()), "unlisted directory")
    raw = source.read_bytes()
    check(hashlib.sha256(raw).hexdigest() == digest, "checksum " + name)
    return json.loads(gzip.decompress(raw))


def unpack(raw):
    return json.loads(base64.b64decode(raw, validate=True))


def schedule(weights):
    """The 20 choices from a reset, with no failures and ties by ascending rank."""
    z = [0] * len(weights)
    winners = []
    for _ in range(20):
        z = [p + w for p, w in zip(z, weights, strict=True)]
        i = z.index(max(z))
        z[i] -= sum(weights)
        winners.append(i + 1)
    check(sum(z) == 0, "priority conservation")
    return winners


def ranks(sequence):
    return [sequence.count(i) for i in RANKS]


def settle(blocks, boundary, subjects, addresses):
    """Compute the next weights from the previous period, then compare with the event."""
    counts = Counter(subjects[i] for h in range(boundary - 19, boundary + 1)
                     for i in (blocks[h]["Users"] or []))
    total = 2 * sum(counts.values())
    predicted = [16 + 48 * (2 * counts[i]) // max(3, total) for i in RANKS]
    vs = unpack(blocks[boundary]["Event"])["validators"]
    check([v["address"] for v in vs] == addresses, "event order")
    check(predicted == [v["weight"] for v in vs], "period settlement")
    return predicted


def next_history(height, current, voters):
    """For these records every filtered list is nonempty, so no fallback is needed."""
    candidates = [i for i in voters if i != current]
    check(candidates, "empty History candidate list")
    return candidates[height % len(candidates)]


def trace_history(blocks, creators, addresses):
    """The block at h records the commit for h-1. Replay choices h+1, for h=20..79."""
    missing = []
    for h in range(20, 80):
        commit = blocks[h]["Wire"]["last_commit"]
        check(int(commit["height"]) == h - 1, "commit height")
        voters = sorted(addresses.index(v["validator_address"]) + 1
                        for v in commit["signatures"] if v["block_id_flag"] == 2)
        check(len(voters) == len(set(voters)), "repeated signer")
        choice = next_history(h, creators[h], voters)
        check(choice == creators[h + 1], "History choice")
        if len(voters) != 4:
            missing.append([h, voters, creators[h], choice])
    return missing


def fixture(folder, row):
    data = capture(folder, f"input-{row['group']}.json.gz", row["fixture"])
    ids = sorted(v["address"] for v in unpack(data["Genesis"])["validators"])
    check(len(set(ids)) == len(ids) == 4, "committee")
    pattern = [ids.index(u) + 1 for u in data["subjects"]]
    check(sorted(pattern) == [1, 2, 3, 4, 4, 4], "work profile")
    subjects = []
    for i, raw in enumerate(data["Inputs"]):
        item = unpack(raw)
        subject = ids.index(item["subject"]) + 1
        check(subject == pattern[i % 6] and item["amount"] == 2, "work input")
        subjects.append(subject)
    return ids, subjects


def observation(folder, row, ids, subjects):
    cell = row["cell"]
    run = capture(folder, row["file"], row["sha256"])
    check(cell == run["cell"] and cell["seconds"] == 32, "trial identity")
    rate = cell["rate"]
    size = rate * cell["seconds"]
    mode = cell["tag"].rstrip("0123456789")
    check(mode in (*POLICIES, "app", "stock", "full"), "policy tag")
    engine = {"stock": "P", "app": "A"}.get(mode, "T")
    rule = mode if mode in POLICIES else "work"
    check((cell["arm"], cell["mode"], cell["verbose"]) == (engine, rule, mode == "full"),
          "engine or policy tag")
    check(len(subjects) >= size, "short input list")
    blocks = {b["Height"]: b for b in run["Blocks"]}
    check(len(blocks) == len(run["Blocks"]), "duplicate height")
    live = [h for h, b in blocks.items() if 0 <= b["Us"] <= END_US]
    check(live == list(range(live[0], live[-1] + 1)), "nonconsecutive reads")
    check(live[0] <= 20 and live[-1] >= 40, "first settled period")
    creators = {}
    for h in live:
        b = blocks[h]
        check(b["Round"] == 0 and b["Wire"]["header"]["proposer_address"] == b["Author"],
              "round or creator")
        creators[h] = ids.index(b["Author"]) + 1
    users = [i for h in live for i in (blocks[h]["Users"] or [])]
    check(users and len(set(users)) == len(users), "duplicate or missing users")
    check(min(users) >= 0 and max(users) < size, "input index")
    first = [creators[h] for h in range(21, 41)]
    result = dict(group=row["group"], rate=rate, policy=mode, blocks=len(live),
                  created=sum(creator == 4 for creator in creators.values()),
                  nonempty=sum(creators[h] == 4 and bool(blocks[h]["Users"]) for h in live),
                  distinct_requests=len(users), block_bytes=sum(blocks[h]["Bytes"] for h in live),
                  subject_scheduled=subjects[:size].count(4),
                  subject_read=sum(subjects[i] == 4 for i in users), first20=first)
    if mode == "work":
        check((cell["period"], cell["budget"]) == (20, 3), "Work configuration")
        weights = settle(blocks, 20, subjects, ids)
        check(first == schedule(weights), "first settled period")
        result["first_weights"] = weights
    if mode == "rr":
        check(first == list(RANKS) * 5, "RR order")
    if rate == 512 and mode in POLICIES:
        check(live[-1] >= 80, "common settled heights")
        seq = [creators[h] for h in range(21, 81)]
        result.update(counts60=ranks(seq), order60="".join(map(str, seq)))
        if mode == "history":
            result["incomplete"] = trace_history(blocks, creators, ids)
        if mode == "work":
            periods = [settle(blocks, h, subjects, ids) for h in (20, 40, 60)]
            check(seq == [i for w in periods for i in schedule(w)], "Work order")
            result["period_weights"] = periods
        if mode == "recent":
            for h in range(20, 80):
                vs = unpack(blocks[h]["Event"])["validators"]
                check([v["address"] for v in vs] == ids, "Recent order")
                check([v["weight"] for v in vs] == [64] * 4, "Recent weights")
    return result


def series(directory):
    folder = ROOT / directory
    trials = {}
    fixtures = {}
    for row in map(json.loads, (folder / "runs.ndjson").read_bytes().splitlines()):
        check(row["status"] == "ok", "incomplete comparison")
        group = row["group"]
        if group not in fixtures:
            fixtures[group] = (row["fixture"], fixture(folder, row))
        digest, (addresses, subjects) = fixtures[group]
        check(row["fixture"] == digest, "unmatched inputs")
        obs = observation(folder, row, addresses, subjects)
        key = (obs["rate"], group, obs["policy"])
        check(key not in trials, "duplicate arm")
        trials[key] = obs
    return trials


def by_policy(main):
    totals = {}
    for name in (*POLICIES, "stock", "app", "full"):
        rows = [main[512, i, name] for i in RANKS]
        keys = ("blocks", "created", "subject_read", "subject_scheduled", "distinct_requests")
        data = {k: sum(t[k] for t in rows) for k in keys}
        if name in POLICIES:
            counts = [t["counts60"] for t in rows]
            data["groups"] = counts
            data["address_rank"] = [sum(col) for col in zip(*counts, strict=True)]
            check(sum(data["address_rank"]) == 240, "common heights")
        if name == "history":
            data["incomplete_lists"] = [t["incomplete"] for t in rows]
            data["complete_lists"] = 240 - sum(len(t["incomplete"]) for t in rows)
        totals[name] = data
    for g in RANKS:
        check(main[512, g, "recent"]["order60"] == main[512, g, "rr"]["order60"] ==
              "1234" * 15, "Recent and RR sequence")
    for name, vector, created in [
        ("work", [54, 48, 49, 89], 114), ("rr", [60] * 4, 79),
        ("history", [78, 2, 80, 80], 103), ("recent", [60] * 4, 83),
    ]:
        check(totals[name]["address_rank"] == vector and totals[name]["created"] == created,
              "settled and timed counts for " + name)
    check(totals["history"]["complete_lists"] == 231, "full signer lists")
    check([row[1] for row in totals["history"]["groups"]] == [0, 0, 0, 2], "second rank")
    for name, read in (("work", 32164), ("stock", 32353), ("rr", 32204)):
        check((totals[name]["subject_scheduled"], totals[name]["subject_read"]) == (32772, read),
              "subject denominator for " + name)
    return totals


def block_bytes(curve):
    pairs = []
    for group in (1, 2):
        row = {"group": group}
        means = []
        for tag in ("stock", "work"):
            obs = curve[1024, group, tag]
            total, n = obs["block_bytes"], obs["distinct_requests"]
            row[tag] = dict(block_bytes=total, distinct_requests=n, blocks=obs["blocks"])
            means.append(Fraction(total, n))
        diff = means[1] - means[0]
        row["work_minus_stock_B_per_request"] = float(diff)
        pairs.append(row)
    check([round(p["work_minus_stock_B_per_request"], 6) for p in pairs] ==
          [-0.617644, -0.287999], "serialized bytes per request")
    return pairs


def compare_offers(main, curve):
    result = {}
    for rate in (128, 256, 512, 768, 1024):
        trials = main if rate == 512 else curve
        indices = RANKS if rate == 512 else (1, 2)
        result[rate] = {}
        for tag in ("stock", "work"):
            sample = [trials[rate, g, tag] for g in indices]
            result[rate][tag] = {key: sum(r[key] for r in sample)
                                 for key in ("created", "blocks", "subject_read", "distinct_requests")}
    return result


def rank_replays(main, early, late):
    result = {}
    permutations_tested = 0
    for rate in (512, 768, 1024):
        sources = [main] if rate == 512 else [early, late]
        work = [s[rate, i, "work"] for s in sources for i in RANKS]
        rr = [s[rate, i, "rr"] for s in sources for i in RANKS]
        periods = []
        for run in work:
            w = run["first_weights"]
            observed = run["first20"].count(4)
            counts = []
            for roles in permutations(range(4)):
                worker = roles.index(3) + 1
                labels = [w[i] for i in roles]
                counts.append(schedule(labels).count(worker))
            permutations_tested += len(counts)
            check(set(counts) == {observed}, "worker count at a different rank")
            check(observed == 7 + int(w == [23, 23, 23, 40]), "settled worker count")
            periods.append(dict(weights=w, measured=observed, permutations=len(counts),
                                minimum=min(counts), maximum=max(counts)))
        sums = [sum(x["first20"].count(4) for x in values) for values in (work, rr)]
        check(sums == ([30, 20] if rate == 512 else [59, 40]), "first settled period")
        result[rate] = dict(periods=periods, positions=20 * len(work), work=sums[0], rr=sums[1])
        for key in ("created", "nonempty", "blocks"):
            result[rate]["timed_32s_" + key] = [sum(x[key] for x in values) for values in (work, rr)]
        for key in ("created", "nonempty"):
            check(all(w[key] > r[key] for w, r in zip(work, rr, strict=True)), "paired " + key)
    check(permutations_tested == 480, "labeled permutation count")
    return dict(by_offer=result, labeled_permutations=permutations_tested,
                timed_order=["work", "rr"])


def controls():
    """All inputs below are constructed. These calculations concern positions only."""
    vectors = 0
    for i in range(21):
        for j in range(21 - i):
            for k in range(21 - i - j):
                c = [i, j, k, 20 - i - j - k]
                check(min(c) <= 5 and (min(c) < 5 or c == [5] * 4), "participation-only bound")
                vectors += 1
    check(vectors == 1771, "count vectors")
    full = []
    for start in RANKS:
        current, seq = start, []
        for h in range(20, 80):
            current = next_history(h, current, RANKS)
            seq.append(current)
        full.append("".join(map(str, seq)))
    check(full[:3] == ["413" * 20] * 3 and full[3] == "3" + full[0][1:], "full-list cycle")
    examples = []
    for jobs in ([1, 1, 1, 3], [15, 15, 15, 46]):
        w = [16 + (48 * x) // sum(jobs) for x in jobs]  # at least three work units
        c = ranks(schedule(w))
        examples.append(dict(two_unit_jobs=jobs, weights=w, counts=c, worker_in_eight=8 * c[3]))
    check([x["worker_in_eight"] for x in examples] == [56, 64], "two fixed schedules")
    return dict(possible_count_vectors=vectors, complete_lists_from_rank=full, fixed=examples)


def report():
    main, curve, early, late = (series(d) for d in FOLDERS)
    check([len(t) for t in (main, curve, early, late)] == [28, 16, 16, 16], "comparison runs")
    common = ("group", "policy", "order60", "counts60", "period_weights", "incomplete")
    return dict(rank_order="Ascending genesis addresses within each run. The worker has rank 4.",
                window="First ingress reads at 0 through 32,000,000 microseconds, including empty blocks.",
                at_512=by_policy(main), all_offers=compare_offers(main, curve),
                bytes_at_1024=block_bytes(curve), heights_21_40=rank_replays(main, early, late),
                constructed_counts=controls(),
                heights_21_80=[{k: v for k, v in main[512, g, p].items() if k in common}
                               for p in POLICIES for g in RANKS])


if __name__ == "__main__":
    print(json.dumps(report(), indent=2, sort_keys=True, allow_nan=False))
