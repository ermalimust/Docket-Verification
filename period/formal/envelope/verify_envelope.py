"""Check normalized results, optionally repeating the isolated Go envelope matrix offline."""

import argparse
from collections import Counter
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
MODULE = Path("external/cometbft-v0.39.3")
GO = "go1.26.5"
OVERLAY = "envelope_test.go.txt"
INPUTS = ("consensus/docket_recovery.go", "consensus/types/height_vote_set.go",
          "types/vote_set.go", "types/validator_set.go", "docket/rules.go")
METHODS = ("defaultSetProposal", "isProposalComplete")


def must(ok, note):
    if not ok:
        raise ValueError(note)


def raw(path):
    return path.read_bytes().replace(b"\r\n", b"\n")


def audit():
    return {name: sha256(raw(HERE / name)).hexdigest() for name in (OVERLAY, "verify_envelope.py")}


def hashes(src):
    out = {name: sha256(raw(src / name)).hexdigest() for name in INPUTS}
    # Bind only the two State methods called directly in this large file.
    # This keeps independent warmup instrumentation outside the subset.
    state = raw(src / "consensus/state.go")
    for method in METHODS:
        pattern = rb"(?ms)^func \(cs \*State\) " + method.encode() + rb"\(.*?^\}\n"
        bodies = re.findall(pattern, state)
        must(len(bodies) == 1, method)
        out["consensus/state.go#" + method] = sha256(bodies[0]).hexdigest()
    return out


def oracle():
    c = Counter()
    for n in (4, 7, 16):
        for r in [*range(n + 2), 128, 129]:
            c["wrong_signer"] += 1
            c["wrong_author"] += 1
            c["wrong_parts"] += 1
            c["invalid_pol"] += 2
            for t in {0, max(0, r - 1), r, r + 1}:
                if t == r:
                    c["valid_fresh"] += 1
                elif (t - r) % n == 0:
                    c["other_round_same_owner"] += 1
                else:
                    c["other_round_other_owner"] += 1
                for u in {0, r - 1, t}:
                    if not 0 <= u < r:
                        continue
                    c["valid_relay" if t <= u else "birth_after_pol"] += 1
                    c.update(("short", "nil", "different", "part_header_only"))
    return dict(c)


def execute(src):
    tool = shutil.which("go")
    must(tool, "go executable required")
    pins, tests = hashes(src), audit()
    dest = src / "consensus/docket_matrix_test.go"
    must(not dest.exists(), "occupied overlay name")
    with tempfile.TemporaryDirectory(prefix="docket-envelope-") as td:
        temp = Path(td).resolve()
        env = dict(os.environ, GOWORK="off", GOENV="off", GOMAXPROCS="2",
                   GOTOOLCHAIN="local", GOPROXY="off", GOSUMDB="off",
                   GOFLAGS="-buildvcs=false", CGO_ENABLED="0",
                   TMP=str(temp), TEMP=str(temp), TMPDIR=str(temp), GOTMPDIR=str(temp))
        version = subprocess.check_output([tool, "version"], cwd=temp, env=env, timeout=30)
        must(version.decode().split()[2] == GO, "requires " + GO)
        source = temp / "envelope_test.go"
        source.write_bytes(raw(HERE / OVERLAY))
        cfg = temp / "overlay.json"
        cfg.write_text(json.dumps({"Replace": {str(dest): str(source)}}), encoding="utf8")
        proc = subprocess.run([tool, "test", "-p=1", "-mod=readonly", "-vet=off", "-overlay",
                               str(cfg), "-count=1", "-v", "-run", "^TestLocalEnvelopeMatrix$",
                               "-timeout=3m", "./consensus"], env=env, cwd=src, timeout=420,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              stdin=subprocess.DEVNULL)
        observed = re.findall(rb"envelope-observations=(\{[^\n\r]+\})", proc.stdout)
        must(proc.returncode == 0 and len(observed) == 1
             and b"--- PASS: TestLocalEnvelopeMatrix" in proc.stdout, "Go overlay failed")
        cases = json.loads(observed[0])
    must(cases == oracle(), "case count mismatch")
    must(hashes(src) == pins and audit() == tests, "source changed during test")
    return dict(go=GO, implementation_sha256_lf=pins, audit_sha256_lf=tests,
                cases=cases, total=sum(cases.values()), sizes=[4, 7, 16])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--src", type=Path, help="run the Go matrix against a prepared period source tree")
    p.add_argument("--record", type=Path, help="save a new record, requires --src and a new file")
    a = p.parse_args()
    if a.record and not a.src:
        p.error("--record requires --src")
    src = a.src.resolve() / MODULE if a.src else None
    if a.record:
        report = execute(src)
        with a.record.open("x", encoding="utf8", newline="\n") as f:
            f.write(json.dumps(report, sort_keys=True, indent=2) + "\n")
        print("Recorded", report["total"], "envelope checks")
        return
    record = json.loads((HERE / "envelope.json").read_bytes())
    must(record["go"] == GO and record["audit_sha256_lf"] == audit()
         and record["cases"] == oracle() and record["total"] == sum(oracle().values())
         and record["sizes"] == [4, 7, 16], "audit source or record mismatch")
    if src:
        must(record["implementation_sha256_lf"] == hashes(src), "implementation mismatch")
        must(record == execute(src), "results differ")
        print("Go replay passed", record["total"], "envelope checks")
    else:
        print("Audit hashes and case counts checked. Go not rerun.")


if __name__ == "__main__":
    main()
