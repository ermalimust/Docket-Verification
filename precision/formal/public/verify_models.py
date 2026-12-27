"""Verify normalized model evidence or repeat all checks with a pinned, user-supplied TLC jar.

Offline. No Java executable or dependency is downloaded. No real keys or network inputs.
Uses one TLC worker per run and a new disposable scratch directory for each run.
"""
from __future__ import annotations
import argparse
import hashlib
import itertools
import json
from pathlib import Path
import re
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
JAR_SHA256 = "660e7b331afbf57249801377f8352d12d953c838bf94e1dedd6b4c42bc6766c8"
# Each positive search must exhaust the queue. Each negative control must
# find the stated predicate violation, never a timeout or a parsing error.
CASES = [
    ("Explore", "DocketRounds", ""),
    ("Progress", "DocketRounds", ""),
    ("Loss", "DocketRounds", "Agreement"),
    ("WithGuard", "DocketRounds", ""),
    ("GuardOff", "DocketRounds", "Witnessed"),
    ("Histories", "TwoHistories", ""),
    ("Coupled", "TwoHistories", "EqualAuthority"),
    ("Authors", "TwoHistories", "SameAuthor"),
    ("Gap", "ChoiceGap", ""),
    ("Legacy", "RoundCap", "Progress"),
    ("Native", "RoundCap", ""),
]
SECOND = {"Explore", "Progress", "Histories", "Gap"}
SOURCES = sorted({"verify_models.py"} | {c + ".cfg" for c, _, _ in CASES}
                 | {m + ".tla" for _, m, _ in CASES})


def must(ok, note):
    if not ok:
        raise ValueError(note)


def source_hashes():
    # Ignore line-ending conversion by a Windows git checkout.
    return {f: hashlib.sha256((HERE / f).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for f in SOURCES}


def product_count():
    """Count reachable paired snapshots by independently enumerating ONE history.

    A snapshot includes the exact-key set. From it the used job keys and
    the number admitted are determined. The genesis committee parameters
    remain fixed. At each height independent choices give the product S x S.
    """
    baseline = (16,) * 4
    zero = (0,) * 4
    states = {(baseline, zero, zero, (), 0)}
    widths = [1]
    issued = 1
    # Empty, two valid presentations of the same job, and a different job.
    submissions = (None, (1, 1, 0, 2), (2, 1, 1, 2), (3, 2, 1, 3))
    for h in range(1, 5):
        nxt = set()
        arcs = 0
        for a, z, u, exact, _ in states:
            targets = set()
            for x, r in itertools.product(submissions, (0, 1)):
                delta = list(z)
                available = list(range(4))
                for _ in range(r + 1):
                    delta = [d + w for d, w in zip(delta, a)]
                    selected = max(available, key=delta.__getitem__)
                    delta[selected] -= sum(a)
                    available.remove(selected)
                used = {submissions[k][1] for k in exact}
                earned = list(u)
                carried = set(exact)
                if x:
                    k, job, beneficiary, units = x
                    if k not in carried and job not in used:
                        carried.add(k)
                        earned[beneficiary] += units
                weights = a
                if h % 2 == 0:
                    weights = tuple(16 + (48 * n) // max(3, sum(earned)) for n in earned)
                    delta, earned = zero, zero
                must(sum(weights) <= 112 and min(weights) >= 16 and sum(delta) == 0, "period")
                targets.add((weights, tuple(delta), tuple(earned), tuple(sorted(carried)),
                             selected + 1))
            nxt.update(targets)
            arcs += len(targets)
        issued += arcs**2
        states = nxt
        widths.append(len(states))
    return dict(single_by_height=widths, paired_distinct=sum(n*n for n in widths),
                paired_generated=issued + len(states)**2)


def run_tlc(jar, name, module, negative, fp):
    with tempfile.TemporaryDirectory(prefix="docket-tlc-") as workdir:
        folder = Path(workdir)
        for file in [module + ".tla", name + ".cfg"]:
            (folder / file).write_bytes((HERE / file).read_bytes().replace(b"\r\n", b"\n"))
        cmd = ["java", "-XX:+UseParallelGC", "-XX:ParallelGCThreads=1",
               "-XX:ActiveProcessorCount=2", "-Xmx312m", "-cp", str(jar), "tlc2.TLC",
               "-config", name + ".cfg", "-workers", "1", "-fp", str(fp),
               "-seed", "207", "-fpmem", "0.18", "-checkpoint", "0",
               "-noGenerateSpecTE", module]
        proc = subprocess.run(cmd, cwd=folder, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=600, stdin=subprocess.DEVNULL)
    log = proc.stdout.decode("utf-8", errors="replace").replace("\r", "")
    counts = re.search(r"(\d+) states generated, (\d+) distinct states found, (\d+) states left on queue\.", log)
    depth = re.search(r"depth of the complete state graph search is (\d+)\.", log)
    must(counts and depth, name + " incomplete TLC run")
    generated, distinct, queued = map(int, counts.groups())
    row = dict(generated=generated, distinct=distinct, queued=queued, depth=int(depth[1]))
    if not negative:
        must(proc.returncode == 0 and "No error has been found" in log and queued == 0, name)
        if name in ("Progress", "Gap", "Native"):
            must("temporal properties for the complete state space" in log, name)
        return dict(**row, outcome="pass")
    if name == "Legacy":
        must(proc.returncode == 13 and "Temporal property Progress was violated" in log, name)
        must('phase = "exhausted"' in log and "Stuttering" in log, name)
        last = log.split("State 388:")[-1]
        must(all(w in last for w in ("sync = TRUE", "certificates = 128", "r = 128",
                                     'phase = "exhausted"')), name)
        return dict(**row, outcome="expected counterexample", predicate=negative,
                    last=dict(r=128, certificates=128, sync=True, phase="exhausted"))
    must(proc.returncode == 12 and f"Invariant {negative} is violated" in log, name)
    last = re.split(r"^State \d+: ", log, flags=re.M)[-1]
    if name in ("Coupled", "Authors"):
        h = int(re.search(r"^/\\ h = (\d+)", last, re.M)[1])
        must(h == (2 if name == "Coupled" else 3), name)
        details = dict(height=h)
    else:
        r = int(re.search(r"^/\\ r = (\d+)", last, re.M)[1])
        ids = list(map(int, re.findall(r"\d+", re.search(r"^/\\ possible = \{([^}]+)\}",
                                                          last, re.M)[1])))
        if name == "GuardOff":
            must(r == 4 and ids == [1] and "origin = {}" in last, name)
        else:
            must(r == 2 and len(set(ids)) == 2 and "<Crash " in log and "<Recover " in log, name)
        details = dict(r=r, different_possible_ids=len(set(ids)))
    return dict(**row, outcome="expected counterexample", predicate=negative, last=details)


def reproduce(jar):
    must(hashlib.sha256(jar.read_bytes()).hexdigest() == JAR_SHA256, "TLC file checksum")
    rows = {}
    for name, module, negative in CASES:
        fp_set = (0, 17) if name in SECOND else (0,)
        for fp in fp_set:
            row = run_tlc(jar, name, module, negative, fp)
            must(rows.setdefault(name, row) == row, name + " fingerprint polynomial cross-check")
            print(name, fp, row["outcome"], row["distinct"], flush=True)
    return dict(tlc="1.8.0", jar_sha256=JAR_SHA256, workers=1, seed=207,
                default_fp=0, secondary_fp=17, repeated=sorted(SECOND),
                source_sha256_lf=source_hashes(), results=rows, product=product_count())


def check(record):
    must(record["jar_sha256"] == JAR_SHA256 and record["source_sha256_lf"] == source_hashes(),
         "source or engine changed")
    rows = record["results"]
    must(set(rows) == {name for name, _, _ in CASES}, "model inventory")
    for name, _, negative in CASES:
        case = rows[name]
        must(case["generated"] >= case["distinct"] > 0 and case["depth"] > 0, name)
        if negative:
            must(case["outcome"] == "expected counterexample" and case["predicate"] == negative,
                 name)
        else:
            must(case["outcome"] == "pass" and case["queued"] == 0, name)
    q = product_count()
    must(record["product"] == q and rows["Histories"]["distinct"] == q["paired_distinct"]
         and rows["Histories"]["generated"] == q["paired_generated"], "paired enumeration")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--jar", type=Path, help="repeat all TLC invocations using this official jar")
    p.add_argument("--record", type=Path, help="write a new normalized result file (cannot replace one)")
    a = p.parse_args()
    if a.record and not a.jar:
        p.error("--record requires --jar")
    if a.jar:
        found = reproduce(a.jar.resolve())
        check(found)
        if a.record:
            with a.record.open("x", encoding="utf8", newline="\n") as out:
                out.write(json.dumps(found, sort_keys=True, indent=2) + "\n")
            return
    recorded = json.loads((HERE / "results.json").read_bytes())
    check(recorded)
    if a.jar:
        must(recorded == found, "TLC results differ")
    print("TLC replay and product count verified" if a.jar else
          "Source hashes, recorded outcomes and independent product count checked. TLC not rerun.")


if __name__ == "__main__":
    main()
