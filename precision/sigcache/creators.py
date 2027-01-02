"""S14. Count blocks attributed to the three-of-six recipient at the ingress."""
import gzip
import hashlib
import json
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
DURATIONS = {1024: 96, 1536: 96, 2048: 32, 4096: 32}


def load(folder, name, manifest):
    raw = (folder / name).read_bytes()
    digest = hashlib.sha256(raw).hexdigest()
    assert digest == manifest[folder.name][name], name
    return json.loads(gzip.decompress(raw)), digest


def counts(root=HERE):
    manifest = json.loads((root / "records.json").read_bytes())
    details = json.loads((root / "tables/detail.json").read_bytes())
    assert len(details) == 36
    results = {}
    for d in details:
        n, arm, rep, pos = (d[k] for k in ("rate", "arm", "rep", "position"))
        i = (rep - 1) % 3 + 1
        assert rep == 3 * list(DURATIONS).index(n) + i
        path = root / "records" / f"load{n}"
        fixture, digest = load(path, f"input-{i}.json.gz", manifest)
        assert digest == d["fixture"] and rep == fixture["rep"]
        subjects = fixture["subjects"]
        worker, freq = Counter(subjects).most_common(1)[0]
        assert freq == 3 and len(subjects) == 6 and len(set(subjects)) == 4
        row, _ = load(path, f"{i}-{pos}-{arm}.json.gz", manifest)
        c, m = row["cell"], d["metrics"]
        assert (c["rep"], c["tag"], c["rate"], c["seconds"]) == (rep, arm, n, DURATIONS[n])
        assert d["seconds"] == DURATIONS[n] and c["period"] == 20
        blocks = row["Blocks"]
        assert len(blocks) == m["verified_height"]
        assert all(b["Height"] == h for h, b in enumerate(blocks, 1))
        # Negative timestamps denote blocks outside the ingress read window.
        seen = [b for b in blocks if 0 <= b["Us"] <= 1_000_000 * DURATIONS[n]]
        assert all(b["Wire"]["header"]["proposer_address"] == b["Author"] for b in blocks)
        assert len(seen) == m["blocks"] and all(b["Author"] in subjects for b in seen)
        after = [b for b in seen if b["Height"] > c["period"]]
        assert [sum(b["Author"] == a for b in after) for a in dict.fromkeys(subjects)] == m["postperiod_authors"]
        tasks = [idx for b in seen for idx in b["Users"]]
        assert len(set(tasks)) == len(tasks) == m["seen_in"]
        key = (n, i, arm)
        assert key not in results
        results[key] = (sum(b["Author"] == worker for b in seen), len(seen),
                        m["postperiod_authors"][0], len(after),
                        sum(subjects[j % len(subjects)] == worker for j in tasks))
    return results


def main():
    if not __debug__:
        raise SystemExit("Please run without -O")
    data = counts()
    print("P=Stock W=Work off C=Work on. Counts are pooled across three equal windows.")
    print("offer arm worker/all by group   pooled   worker/s  share%  after height 20  shared reads naming worker")
    for n, seconds in DURATIONS.items():
        values = {}
        for a in "PWC":
            rows = [data[n, i, a] for i in (1, 2, 3)]
            w, t, post, pt, reads = map(sum, zip(*rows))
            values[a] = w
            groups = " ".join(f"{r[0]}/{r[1]}" for r in rows)
            print(n, a, groups, f"{w}/{t} {w/(3*seconds):.3f} {100*w/t:.2f} {post}/{pt}", reads)
        for a in "PW":
            diff = [data[n, i, "C"][0] - data[n, i, a][0] for i in (1, 2, 3)]
            print(f"On vs {a} change {100*(values['C']/values[a]-1):+.2f}% paired differences", diff)


if __name__ == "__main__":
    main()
