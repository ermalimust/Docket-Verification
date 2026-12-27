"""Finite tests of the shared-budget gap and its sharp scheduling examples."""

import argparse
from collections import Counter
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
ENGINE = Path("external/cometbft-v0.39.3")
GO = "go1.26.5"
OVERLAY = "gap_test.go.txt"


def must(ok, note):
    if not ok:
        raise ValueError(note)


def raw(f):
    return f.read_bytes().replace(b"\r\n", b"\n")


def cycle(z, a):
    n = len(a)
    eligible = list(range(n))
    permutation = []
    for _ in range(n):
        z = [x + b for x, b in zip(z, a)]
        winner = max(eligible, key=z.__getitem__)
        z[winner] -= sum(a)
        eligible.remove(winner)
        permutation.append(winner)
    return z, permutation


def longest_zero_run(mask, n):
    return max(map(len, format(mask, "0%db" % n).split("1")))


def finite(n, c, limit, baselines):
    """Check all starting offsets in the first of two consecutive cycles.

    For each D, the longest internal run is obtained from the bit pattern
    in cycle one. The only additional possibility is the terminal run
    followed by the initial run in cycle two. Both can start in cycle one,
    except that a zero terminal run need not count an initial run of cycle
    two. Including it only tests an extra legal starting point.
    """
    size = 1 << n
    masks = range(1, size)
    parts = [(s & (s - 1), (s & -s).bit_length() - 1) for s in masks]
    internal = [longest_zero_run(s, n) for s in range(size)]
    m = [n - s.bit_count() for s in range(size)]
    totals = Counter()
    priorities = []
    for p in product(range(-limit, limit + 1), repeat=n - 1):
        if abs(sum(p)) <= limit:
            priorities.append(p + (-sum(p),))
    for x in product(range(c + 1), repeat=n):
        budget = sum(x)
        if budget > c:
            continue
        totals["bonus_vectors"] += 1
        # Taking c' equal to actual expenditure gives the strongest
        # count-only bound for each vector, including expenditure zero.
        heavier = [0]
        for outside_size, (tail, j) in zip(m[1:], parts):
            new = sum(1 << i for i in range(n) if x[i] > x[j])
            heavy = new & heavier[tail] if tail else new
            # Independent arithmetic check against the amount left for outsiders.
            dmask = tail | (1 << j)
            common = sum(x[i] for i in range(n) if dmask >> i & 1)
            peak = max(x[i] for i in range(n) if dmask >> i & 1)
            must(heavy.bit_count() <= min(outside_size, (budget - common) // (1 + peak)),
                 "integer packing")
            heavier.append(heavy)
        for b in baselines:
            a = tuple(b + value for value in x)
            for z0 in priorities:
                z1, first = cycle(z0, a)
                _, second = cycle(z1, a)
                totals["two_cycle_schedules"] += 1
                # Initially a set bit denotes an identity. Map those bits
                # independently to positions in each generated permutation.
                first_pos, second_pos = [0] * n, [0] * n
                suffix, prefix = [0] * n, [0] * n
                for k in range(n):
                    first_pos[first[k]] = 1 << k
                    second_pos[second[k]] = 1 << k
                    if k:
                        prefix[k] = prefix[k - 1] | (1 << second[k - 1])
                        suffix[n - 1 - k] = suffix[n - k] | (1 << first[n - k])
                pos, nxt = [0], [0]
                tight = 0
                strictly_smaller = 0
                for s, (tail, j) in enumerate(parts, 1):
                    p = pos[tail] | first_pos[j]
                    q = nxt[tail] | second_pos[j]
                    pos.append(p)
                    nxt.append(q)
                    A = suffix[p.bit_length() - 1]
                    B = prefix[(q & -q).bit_length() - 1]
                    overlap = A & B
                    if overlap & ~heavier[s]:
                        raise ValueError("an outsider returned without a strict weight advantage")
                    gap = max(internal[p], A.bit_count() + B.bit_count())
                    bound = m[s] + heavier[s].bit_count()
                    if gap > bound:
                        raise ValueError("gap bound")
                    tight += int(m[s] > 0 and gap == bound)
                    strictly_smaller += int(bound < 2 * m[s])
                totals["tight_nonempty_outside"] += tight
                totals["strict_improvements_over_twice_outside"] += strictly_smaller
    count = totals["two_cycle_schedules"]
    must(count == len(priorities) * len(baselines) * totals["bonus_vectors"], "scope")
    return dict(n=n, largest_bonus_sum=c, baselines=list(baselines), priority_magnitude=limit,
                zero_sum_priority_vectors=len(priorities), **totals,
                ready_set_checks=count * (size - 1),
                first_cycle_start_offsets_covered=count * (size - 1) * n)


def sharp():
    """Reach the full outside gap from a zero settlement in at most 16 commits.
    Precede the last height by j blocks ending after the g heavy outsiders.
    The first of those heights starts with p complete failure cycles.
    """
    from math import gcd
    digest = sha256()
    examples = trivial = checks = commits = maxpre = 0
    sample = {}
    for n in (4, 7, 10, 13, 16):
        for d in range(1, n + 1):
            for c in range(1, 65):
                m = n-d
                g = min(m, 16*c)
                u = tuple(int(d <= i < d+g) for i in range(n))
                weights = tuple(16 + 16*c*v//max(c, sum(u)) for v in u)
                extra = 16*c//max(c,g)
                factor = gcd(16,extra)
                j = extra//factor if g else 0
                p = 16//factor-1
                lengths = [p*n+g] + [g]*(j-1) if j else []
                maxpre = max(maxpre,j)
                commits += j
                z = [0]*n
                for h,L in enumerate(lengths+[n+g+1 if m else 1]):
                    order = []
                    for t in range(L):
                        if t%n == 0:
                            free = list(range(n))
                        z = [a+b for a,b in zip(z,weights)]
                        i = max(free,key=z.__getitem__)
                        free.remove(i)
                        z[i] -= sum(weights)
                        order.append(i)
                        digest.update((",".join(map(str,[n,d,c,h,t,i,*z])) + "\n").encode())
                        checks += 1
                        if h==j and t==n-1:
                            must(not any(z),"return to zero")
                    if h<j:
                        must(order[-g:]==list(range(d,d+g)), "prefix suffix")
                    elif not m:
                        must(order==[0],"every member ready")
                        trivial += 1
                    else:
                        must(order[:d]==list(range(d)), "ready prefix")
                        gap = next(i for i,v in enumerate(order[d:]) if v<d)
                        must(gap==m+g and order[-1]==0,"sharp gap")
                        examples += 1
                        if (n,d,c)==(16,11,3):
                            sample=dict(n=n,d=d,c=c,bonus=extra,paths=lengths,
                              sequence=[v+1 for v in order],outside=gap)
    must(sample["outside"]==10 and maxpre<20,"deployed example")
    return dict(sharp_nontrivial=examples,all_ready=trivial,prefix_commits=commits,
                longest_prefix=maxpre,replay_picks=checks,schedule_sha256=digest.hexdigest(),
                example=sample)


def compare_go(tree, expected):
    go = shutil.which("go")
    must(go, "go required")
    src = tree / ENGINE
    rules = src / "docket/rules.go"
    pin = sha256(raw(rules)).hexdigest()
    dest = src / "docket/docket_gap_test.go"
    must(not dest.exists(), "overlay placeholder occupied")
    with tempfile.TemporaryDirectory(prefix="docket-gap-") as td:
        folder = Path(td).resolve()
        env = dict(os.environ, GOMAXPROCS="2", CGO_ENABLED="0", GOWORK="off", GOENV="off",
                   GOPROXY="off", GOSUMDB="off", GOTOOLCHAIN="local", GOFLAGS="-buildvcs=false",
                   GOTMPDIR=td, TEMP=td, TMP=td, TMPDIR=td)
        v = subprocess.check_output([go, "version"], cwd=folder, env=env, timeout=30)
        must(v.decode().split()[2] == GO, "requires " + GO)
        test = folder / "gap_test.go"
        test.write_bytes(raw(HERE / OVERLAY))
        overlay = folder / "gap.json"
        overlay.write_text(json.dumps({"Replace": {str(dest): str(test)}}), encoding="utf8")
        cmd = [go, "test", "-p=1", "-mod=readonly", "-vet=off", "-overlay", str(overlay),
               "-count=1", "-v", "-run", "^TestBudgetGapWitnesses$", "-timeout=3m", "./docket"]
        proc = subprocess.run(cmd, cwd=src, env=env, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=420)
        msg = re.findall(rb"gap-test=(\d+),([0-9a-f]{64})", proc.stdout)
        must(proc.returncode == 0 and b"--- PASS: TestBudgetGapWitnesses" in proc.stdout
             and len(msg) == 1, "Go overlay failed")
        must(int(msg[0][0]) == expected["replay_picks"]
             and msg[0][1].decode() == expected["schedule_sha256"], "Go vs Python")
        must(sha256(raw(rules)).hexdigest() == pin, "source changed")
        return pin


def main():
    arg = argparse.ArgumentParser(description=__doc__)
    arg.add_argument("--src", type=Path, help="also run Go Replay against the constructive examples")
    arg.add_argument("--record", type=Path, help="create a fresh record alongside existing results")
    a = arg.parse_args()
    if a.record and not a.src:
        arg.error("--record requires --src")
    scope = [finite(4, 4, 3, (1, 2)), finite(7, 3, 1, (1,))]
    constructive = sharp()
    pins = {f: sha256(raw(HERE / f)).hexdigest() for f in (OVERLAY, "verify_gap.py")}
    record = dict(audit_sha256_lf=pins, go=GO, finite=scope, constructive=constructive)
    if a.src:
        record["rules_sha256_lf"] = compare_go(a.src.resolve(), constructive)
    if a.record:
        with a.record.open("x", encoding="utf8", newline="\n") as f:
            f.write(json.dumps(record, indent=2, sort_keys=True) + "\n")
    else:
        original = json.loads((HERE / "gap.json").read_bytes())
        if not a.src:
            original.pop("rules_sha256_lf")
        must(record == original, "source or computation differs")
    print(sum(case["ready_set_checks"] for case in scope), "schedule and ready-set checks")
    print("Constructive examples", constructive)
    print("Go Replay matched" if a.src else "Go not rerun.")


if __name__ == "__main__":
    main()
