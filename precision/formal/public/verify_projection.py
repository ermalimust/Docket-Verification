"""Replay the period machine, then compare all normalized paired states and edges to TLC.

The full check needs a prepared source tree, Go, offline module cache, Java and
the pinned TLC jar. The tests are injected into a scratch overlay only.
"""
from __future__ import annotations
import argparse
import hashlib
import itertools
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from verify_models import HERE, JAR_SHA256, check, must, product_count

APP = Path("code/cometbft_integration")
CONSENSUS = Path("external/cometbft-v0.39.3")
IMPLEMENTATION = [APP / "app/application.go", APP / "app/docket_transition.go",
                  APP / "workpolicy/policy.go", CONSENSUS / "docket/rules.go",
                  CONSENSUS / "docket/storage.go", CONSENSUS / "state/docket_predecessor.go",
                  CONSENSUS / "consensus/docket_recovery.go", CONSENSUS / "types/validator_set.go"]
AUDIT = [Path(x) for x in ("verify_projection.py", "app_projection_test.go.txt",
                            "consensus_projection_test.go.txt", "verify_models.py",
                            "Histories.cfg", "TwoHistories.tla")]
GENESIS = ((16,) * 4, (0,) * 4, (0,) * 4, (), (), 0, 0)
GO_VERSION = "go1.26.5"


def hashes(where, entries):
    return {s.as_posix(): hashlib.sha256((where / s).read_bytes().replace(b"\r\n", b"\n")).hexdigest()
            for s in entries}


def digest(values):
    return hashlib.sha256(json.dumps(sorted(values), separators=(",", ":")).encode()).hexdigest()


def history_side(line):
    # Fail if the TLA+ record changes, including native key or power.
    line = " ".join(line.split())
    rules = '[epoch |-> 1, f |-> 1, lock |-> "native", commit |-> "native"]'
    must(line.startswith("[ rules |-> " + rules + ","), "TLC common observer")
    reg = r"\[key \|-> (\d+), power \|-> (\d+), priority \|-> (-?\d+)\]"
    rows = [tuple(map(int, t)) for t in re.findall(reg, line)]
    must([(k, v) for k, v, _ in rows] == [(1, 1), (2, 1), (3, 1), (4, 1)], "TLC committee")

    def field(k, form):
        f = re.search(r"\b" + k + r" \|-> " + form, line)
        must(f, "TLC field " + k)
        return f[1]

    def seq(k):
        items = tuple(map(int, field(k, r"<<([0-9, ]+)>>").split(",")))
        must(len(items) == 4, k)
        return items

    def keys(k):
        raw = field(k, r"\{([0-9, ]*)\}").strip()
        return tuple(sorted(map(int, raw.split(",")))) if raw else ()

    return (seq("weights"), tuple(z for _, _, z in rows), seq("earned"), keys("exact"),
            keys("used"), int(field("accepted", r"(\d+)")), int(field("creator", r"(\d+)")))


def read_graph(dot):
    vertices, links = {}, []
    for line in dot.read_text(encoding="utf8").splitlines():
        link = re.match(r"^(-?\d+) -> (-?\d+) ", line)
        if link:
            links.append(link.groups())
            continue
        vertex = re.match(r'^(-?\d+) \[label=("(?:\\.|[^"\\])*")', line)
        if not vertex:
            continue
        pieces = re.split(r"(?m)^/\\ (left|right|h) = ", json.loads(vertex[2]))
        fields = dict(zip(pieces[1::2], pieces[2::2]))
        must(len(pieces) == 7 and vertex[1] not in vertices, "TLC vertex")
        vertices[vertex[1]] = (int(fields["h"]), history_side(fields["left"]),
                               history_side(fields["right"]))
    nodes = set(vertices.values())
    edges = {(vertices[p], vertices[t]) for p, t in links}
    ref = product_count()
    must(len(vertices) == len(nodes) == ref["paired_distinct"], "TLC node count")
    must(len(links) == len(edges) == ref["paired_generated"] - 1, "TLC edge count")
    return nodes, edges


def transition(previous, h, x, r):
    """One edge, including the priority shown by Replay before boundary clearing."""
    a, z, u, exact, used, admitted, _ = previous
    free = list(range(4))
    for _ in range(r + 1):
        z = [v + w for v, w in zip(z, a)]
        who = max(free, key=z.__getitem__)
        z[who] -= sum(a)
        free.remove(who)
    picked_z = tuple(z)
    if x:
        job = 1 if x in (1, 2) else 2
        if job not in used and x not in exact:
            exact = tuple(sorted(exact + (x,)))
            used = tuple(sorted(used + (job,)))
            u = list(u)
            u[0 if x == 1 else 1] += 2 if x <= 2 else 3
            admitted += 1
    if h % 2 == 0:
        a = tuple(16 + 48 * y // max(3, sum(u)) for y in u)
        z, u = (0,) * 4, (0,) * 4
    return (a, tuple(z), tuple(u), exact, used, admitted, who + 1), picked_z


def read_rows(rows_file):
    document = json.loads(rows_file.read_bytes())
    addresses = sorted(document["Keys"])
    must(len(addresses) == 4 and len(document["Rows"]) == 4680, "Go prefix coverage")
    levels = [{GENESIS}] + [set() for _ in range(4)]
    steps = [set() for _ in range(4)]
    prefixes = [(0, GENESIS)]
    terminals = 0
    for i, row in enumerate(document["Rows"], start=1):
        parent, action = divmod(i - 1, 8)
        x, r = divmod(action, 2)
        height, prior = prefixes[parent]
        h = height + 1
        must((row["Parent"], row["Claim"], row["Round"], row["Height"]) == (parent, x, r, h),
             "Go prefix order")
        target = (tuple(row["Weights"]), tuple(row["Priority"]), tuple(row["Earned"]),
                  tuple(row["Exact"]), tuple(row["Used"]), row["Accepted"], row["Creator"])
        expected, z = transition(prior, h, x, r)
        must(target == expected and row["Added"] == expected[-2] - prior[-2], "Go settlement")
        pick = row["Pick"]
        got = [(v["Address"], v["Weight"], v["Priority"]) for v in pick["Rows"]]
        must(got == list(zip(addresses, prior[0], z)) and pick["Leader"] == addresses[expected[-1] - 1],
             "Go pre-settlement choice")
        prefixes.append((h, target))
        levels[h].add(target)
        steps[height].add((prior, target))
        terminals += int(h == 4)
    must(terminals == 4096, "Go leaves")
    return levels, steps


def compare(rows_file, dot):
    levels, steps = read_rows(rows_file)
    widths = list(map(len, levels))
    must(widths == product_count()["single_by_height"], "single widths")
    paired = {(h, a, b) for h, states in enumerate(levels)
              for a, b in itertools.product(states, repeat=2)}
    arcs = {((h, a, b), (h + 1, c, d)) for h, rel in enumerate(steps)
            for (a, c), (b, d) in itertools.product(rel, repeat=2)}
    loops = {(s, s) for s in paired if s[0] == 4}
    nodes, edges = read_graph(dot)
    must(nodes == paired and arcs | loops == edges, "TLC vs normalized Go product")
    return dict(single_prefix_edges=4680, single_terminal_traces=4096, single_by_height=widths,
                single_advancing_edges=list(map(len, steps)), paired_states=len(paired),
                paired_advances=len(arcs), paired_terminal_loops=len(loops),
                paired_states_sha256=digest(paired), paired_edges_with_loops_sha256=digest(edges))


def tlc_dot(jar, work):
    for filename in ("TwoHistories.tla", "Histories.cfg"):
        (work / filename).write_bytes((HERE / filename).read_bytes().replace(b"\r\n", b"\n"))
    cmd = ["java", "-XX:+UseParallelGC", "-XX:ParallelGCThreads=1",
           "-XX:ActiveProcessorCount=2", "-Xmx312m", "-cp", str(jar), "tlc2.TLC",
           "-config", "Histories.cfg", "-workers", "1", "-fp", "0",
           "-seed", "207", "-fpmem", "0.18", "-checkpoint", "0",
           "-dump", "dot", "history.dot", "-noGenerateSpecTE", "TwoHistories"]
    proc = subprocess.run(cmd, cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, timeout=600)
    must(proc.returncode == 0 and b"No error has been found" in proc.stdout and
         b"19150 states generated, 2914 distinct states found, 0 states left on queue." in proc.stdout,
         "TLC history run")
    return work / "history.dot"


def overlay(src, work):
    go = shutil.which("go")
    must(go, "Go is required")
    env = dict(os.environ, TMP=str(work), TEMP=str(work), TMPDIR=str(work), GOTMPDIR=str(work),
               GOMAXPROCS="2", GOWORK="off", GOENV="off", GOTOOLCHAIN="local", GOPROXY="off",
               GOSUMDB="off", GOFLAGS="-buildvcs=false", CGO_ENABLED="0",
               DOCKET_PROJECTION_FILE=str(work / "rows.json"))
    out = subprocess.check_output([go, "version"], env=env, cwd=work, timeout=30)
    must(out.decode().split()[2] == GO_VERSION, "expected " + GO_VERSION)
    for pkg, module, marker in (("app", APP, "verified 4680 application edges"),
                                ("consensus", CONSENSUS, "verified 4680 native projections")):
        test = work / (pkg + "_projection_test.go")
        test.write_bytes((HERE / (test.name + ".txt")).read_bytes())
        dest = src / module / pkg / "docket_bounded_projection_test.go"
        must(not dest.exists(), "overlay placeholder occupied")
        config = work / (pkg + ".json")
        config.write_text(json.dumps({"Replace": {str(dest): str(test)}}), encoding="utf8")
        cmd = [go, "test", "-p=1", "-mod=readonly", "-vet=off", "-overlay", str(config),
               "-count=1", "-v", "-run", "^TestJointHistoryProjection$", "-timeout=20m", "./" + pkg]
        proc = subprocess.run(cmd, env=env, cwd=src / module, stdin=subprocess.DEVNULL,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=1350)
        must(proc.returncode == 0 and marker.encode() in proc.stdout and
             b"--- PASS: TestJointHistoryProjection" in proc.stdout,
             pkg + " overlay failed. Check toolchain, offline module cache and source version.")
        print(marker, flush=True)
    return work / "rows.json"


def reproduce(src, jar):
    must(hashlib.sha256(jar.read_bytes()).hexdigest() == JAR_SHA256, "TLC checksum")
    original = hashes(src, IMPLEMENTATION)
    scripts = hashes(HERE, AUDIT)
    with tempfile.TemporaryDirectory(prefix="docket-projection-") as folder:
        work = Path(folder).resolve()
        dot = tlc_dot(jar, work)
        result = compare(overlay(src, work), dot)
    must(original == hashes(src, IMPLEMENTATION) and scripts == hashes(HERE, AUDIT),
         "source changed during verification")
    return dict(jar_sha256=JAR_SHA256, go=GO_VERSION, audit_sha256_lf=scripts,
                implementation_sha256_lf=original, result=result)


def inspect(record, src):
    must(record["jar_sha256"] == JAR_SHA256 and record["go"] == GO_VERSION,
         "tool version")
    must(record["audit_sha256_lf"] == hashes(HERE, AUDIT), "audit source mismatch")
    implementation = record["implementation_sha256_lf"]
    must(set(implementation) == {s.as_posix() for s in IMPLEMENTATION}, "file coverage")
    if src:
        must(implementation == hashes(src, IMPLEMENTATION), "implementation mismatch")
    q = record["result"]
    counts = product_count()
    widths = counts["single_by_height"]
    must(q["paired_states"] == counts["paired_distinct"] and q["single_by_height"] == widths,
         "normalized state count")
    must(q["single_prefix_edges"] == sum(8**h for h in range(1, 5))
         and q["single_terminal_traces"] == 8**4, "prefix count")
    must(q["paired_terminal_loops"] == widths[-1]**2
         and q["paired_advances"] == sum(n*n for n in q["single_advancing_edges"])
         and q["paired_advances"] + q["paired_terminal_loops"] + 1 == counts["paired_generated"],
         "normalized edge count")
    for name in ("paired_states_sha256", "paired_edges_with_loops_sha256"):
        must(re.fullmatch(r"[0-9a-f]{64}", q[name]), "graph digest format")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--src", type=Path, help="root containing code/ and external/ (checks source hashes)")
    p.add_argument("--jar", type=Path, help="add to --src to run TLC and the actual Go overlays offline")
    p.add_argument("--record", type=Path, help="record fresh results in a NEW file during a full run")
    a = p.parse_args()
    if a.jar and not a.src or a.record and not a.jar:
        p.error("full run requires --src and --jar")
    src = a.src.resolve() if a.src else None
    check(json.loads((HERE / "results.json").read_bytes()))
    if a.record:
        data = reproduce(src, a.jar.resolve())
        inspect(data, src)
        with a.record.open("x", encoding="utf8", newline="\n") as f:
            f.write(json.dumps(data, indent=2, sort_keys=True) + "\n")
        print("Recorded exact Go/TLC product agreement.")
        return
    record = json.loads((HERE / "projection.json").read_bytes())
    inspect(record, src)
    if a.jar:
        must(record == reproduce(src, a.jar.resolve()), "computed graph or source hashes differ")
        print("Exact equality checked for 2914 paired states, 17300 advancing edges and 1849 terminal loops.")
    else:
        print("Recorded counts and audit hashes checked. Go and TLC not rerun.")
        if src:
            print("Implementation subset matches.")


if __name__ == "__main__":
    main()
