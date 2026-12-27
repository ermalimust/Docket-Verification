"""Independent schedule parity check for the reconstructed Go source.

Python 3.11+ and Go 1.26.5, standard libraries only. No network service needed.
Usage: python -B go_period_parity.py ../src --verify go_period_results.json

Compile the exact work settlement and selection functions, including the
application's ordinary end-of-height branch, in a disposable module. Pin
the public excerpts before building. Inputs contain integers only.
This compares arithmetic behavior, not the entire host state machine.
"""
from argparse import ArgumentParser
from collections import Counter
from hashlib import sha256
from itertools import product
import json
import os
from pathlib import Path
import random
import shutil
import subprocess
import tempfile


def check(ok, diagnostic):
    if not ok:
        raise ValueError(diagnostic)


def digest(s):
    return sha256(s.encode()).hexdigest()


def cut(s, begin, end):
    check(s.count(begin) == s.count(end) == 1, "source markers changed")
    return s[s.index(begin):s.index(end)]


SOURCE = {
    "rules.go": "a694d6d998a1848437f703e144a17d60dbd7d7b3b6703d244413870a161f7795",
    "state_types": "7fd8a84e84e295dc4c1bda1084d5f099d6ee337bbbb54fedbcfefcf0807abed6",
    "settle_projection_finish": "c4f380a9324c094257b74f87fbe727e8305318f4f6dad07b2609ce20bd29df98",
    "settle": "9bc988f4f1b1b804a63b37dcffa1989e05d7ba07b85cd71e084643c4f02ed8fc",
    "Advance": "be94062ad548832fbc20cca7a227d6b0bf9330c591f2602ef26e575051a334ce",
    "Replay": "a6890bb43c068012a2cbdc867666b3481b4f46455e5ab778ca1e242baf13a3e0",
}

PRELUDE = '''package main
import (
 "encoding/json"
 "errors"
 "fmt"
 "math"
 "os"
 "reflect"
 "sort"
 "strings"
 "github.com/cometbft/cometbft/docket"
)
'''

DRIVER = '''
type Input struct {
 Op string
 U, A, Z []int64
 C, H, E int64
 R int32
 Mask int
}
func run(in Input) []int64 {
 n:=len(in.A)
 s:=State{Baseline:1, Cap:in.C, Period:in.E, Height:in.H, Mode:"work"}
 cfg:=docket.Rules{Version:docket.Version, Chain:"integer-check", Period:in.E, Budget:in.C, Mode:"work"}
 ids:=map[string]int64{}
 excluded:=map[string]bool{}
 for i:=0;i<n;i++{
    addr:=fmt.Sprintf("%040X",i+1)
    ids[addr]=int64(i+1)
    pk:=make([]byte,32)
    pk[0]=byte(i+1)
    cfg.Members=append(cfg.Members,docket.Member{Address:addr,Power:1,Key:pk})
    s.Validators=append(s.Validators,ValidatorState{Address:addr,Work:in.U[i],Weight:in.A[i],Priority:in.Z[i]})
    if in.Mask & (1<<i)!=0 { excluded[addr]=true }
 }
 var rows []docket.Row
 var leader string
 var err error
 switch in.Op{
 case "finish":
    if err=finish(&s,"","",nil);err!=nil{return nil}
    rows=projection(s)
    leader=s.Proposer
 case "step":
    rows=projection(s)
    leader,err=docket.Advance(rows,excluded)
    if err!=nil{return nil}
 case "replay":
    rows=projection(s)
    v,e:=docket.New(cfg,in.H,fmt.Sprintf("%064X",1),make([]byte,32),rows)
    if e!=nil{panic(e)}
    p:=docket.Packet{Base:v.Base,Round:in.R}
    out,e:=v.Replay(p)
    if e!=nil{return nil}
    if !reflect.DeepEqual(v.Rows,projection(s)){panic("replay mutated input")}
    checked,e:=v.Author(docket.Encode(p),out.Leader)
    if e!=nil||!reflect.DeepEqual(checked,out){panic("inconsistent decoding")}
    leader,rows=out.Leader,out.Rows
 default:panic("operation")
 }
 out:=[]int64{ids[leader]}
 for i,v:=range rows {
    if ids[v.Address]!=int64(i+1) {panic("membership")}
    out=append(out,v.Weight,v.Priority,s.Validators[i].Work)
 }
 return out
}
func main(){
 dec:=json.NewDecoder(os.Stdin)
 var batch []Input
 if e:=dec.Decode(&batch); e!=nil{panic(e)}
 ans:=make([][]int64,0,len(batch))
 for _,in:=range batch{ans=append(ans,run(in))}
 if e:=json.NewEncoder(os.Stdout).Encode(ans);e!=nil{panic(e)}
}
'''


def sources(src):
    app = src / "code/cometbft_integration/app"
    rules = (src / "external/cometbft-v0.39.3/docket/rules.go").read_text(encoding="utf8")
    types = cut((app / "application.go").read_text(encoding="utf8"),
                "type ValidatorState struct {", "// Two lookup tables")
    funcs = cut((app / "docket_transition.go").read_text(encoding="utf8"),
                "func settle(", "func (a *Application) process(")
    checks = {
        "rules.go": rules,
        "state_types": types,
        "settle_projection_finish": funcs,
        "settle": cut(funcs, "func settle(", "func projection("),
        "Advance": cut(rules, "func Advance(", "// Each complete cycle"),
        "Replay": cut(rules, "func (x Instance) Replay(", "func Decode("),
    }
    for k, body in checks.items():
        check(digest(body) == SOURCE[k], "pinned Go source changed: " + k)
    return rules, PRELUDE + types + funcs + DRIVER


def run(args, directory, env, raw=b"", timeout=75):
    p = subprocess.run([str(v) for v in args], cwd=directory, env=env,
                       input=raw, capture_output=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError(p.stderr.decode("utf8", "replace")[-1200:])
    return p.stdout


def explicit(a, z, r, excluded=0):
    # For all regular rounds, update the Python model position by position.
    # For very large r, use N_i(s)=q at each s=q*n and derive the remaining
    # comparisons from the absolute index and individual charge counts.
    n = len(a)
    W = sum(a)
    if r < 1000:
        z = z.copy()
        for _ in range(r + 1):
            if excluded == 2**n - 1:
                excluded = 0
            z = [v + w for v, w in zip(z, a)]
            p = min((i for i in range(n) if excluded & (1 << i) == 0),
                    key=lambda i: (-z[i], i))
            z[p] -= W
            excluded |= 1 << p
        return p, z
    q, rem = divmod(r, n)
    counts = [q] * n
    for s in range(q * n + 1, r + 2):
        p = max((i for i in range(n) if counts[i] == q),
                key=lambda i: z[i] + s * a[i] - W * counts[i])
        counts[p] += 1
    check(sum(counts) == r + 1, "charge count")
    return p, [v + (r + 1) * w - W * t for v, w, t in zip(z, a, counts)]


def oracle(x):
    a, z, u = x["A"], x["Z"], x["U"]
    c = x["C"]
    if x["Op"] == "finish":
        if x["H"] % x["E"] == 0:
            if (not 1 <= c <= 64 or min(u) < 0 or sum(u) >= 2**63
                or max(u) * (16 * c) >= 2**63):
                return None
            a = [16 + 16 * c * v // max(c, sum(u)) for v in u]
            z = [0] * len(a)
            u = [0] * len(a)
        p = max(range(len(a)), key=lambda j: z[j] + a[j])
    elif x["Op"] == "step":
        p, z = explicit(a, z, 0, x["Mask"])
    elif x["Op"] == "replay":
        if x["R"] < 0:
            return None
        p, z = explicit(a, z, x["R"])
    else:
        raise RuntimeError("unhandled input")
    return [p + 1] + [y for part in zip(a, z, u) for y in part]


def case(kind, a, z, c=3, u=None, h=1, E=20, r=0, mask=0):
    return dict(Op=kind, A=a, Z=z, U=u if u is not None else [0] * len(a),
                C=c, H=h, E=E, R=r, Mask=mask)


def paper_examples():
    # First close a period with the listed totals. Then check each creation
    # path of the next period and the post-commit branch separately. The next
    # period receives no work, hence the following settlement reverts to b.
    profiles = [
        (3, 20, [3, 1, 1, 1], {}, set()),
        (3, 20, [3, 0, 0, 0], {}, {1}),
        (3, 20, [0, 0, 0, 0], {}, {1}),
        (3, 20, [3] + [0] * 6, {}, {1, 2}),
        (3, 20, [0] * 7, {}, {1, 2}),
        (3, 20, [8] * 7, {}, set()),
        (3, 20, [1, 47, 0, 0], {}, set()),
        (3, 20, [1, 48, 0, 0], {}, set()),
        (3, 6, [8, 0, 0, 0], {}, set()),
        (3, 6, [8, 0, 0, 0], {1: 8}, set()),
        (64, 20, [192, 64, 64, 64], {}, set()),
        (64, 20, [64, 0, 0, 0], {}, set()),
        (3, 20, [6, 21, 49, 15], {}, set()),
        (3, 20, [7, 21, 49, 15], {}, set()),
        (3, 200, [3] + [0] * 6, {}, set()),
        (3, 200, [3] + [0] * 6, {3: 1}, set()),
        # Charged turns 3 and 5 are first choices at committed heights 3 and 4.
        (3, 20, [3] + [0] * 6, {3: 1, 4: 1}, set()),
        (3, 200, [3] + [0] * 6, {3: 1, 4: 1}, set()),
        (4, 44, [2, 2] + [0] * 5, {}, set()),
        (4, 40, [2, 2] + [0] * 5, {}, {7}),
        (4, 36, [2, 2] + [0] * 5, {}, {6, 7}),
    ]
    for c, E, work, special, absent in profiles:
        n = len(work)
        z = [0] * n
        yield "paper_settle", case("finish", [16] * n, z, c, work, E, E)
        w = [16 + 16 * c * v // max(c, sum(work)) for v in work]
        for step in range(1, E + 1):
            r = special.get(step, 0)
            p, new = explicit(w, z, r)
            while p + 1 in absent:
                r += 1
                check(r < n, "omission without progress")
                p, new = explicit(w, z, r)
            yield "paper_creation", case("replay", w, z, c, h=E + step, E=E, r=r)
            z = new
            yield "paper_finish", case("finish", w, z, c, h=E + step, E=E)


def cases():
    yield from paper_examples()
    zero = [0] * 4
    ones = [16] * 4
    for c in (1, 2, 3, 4, 6, 64):
        for u in product(range(7), repeat=4):
            yield "boundary_grid", case("finish", ones, [1, -1, 0, 0], c, list(u), 20)
    # Four-member unscaled bonus grid, all eligible nonempty subsets, and
    # each possible three-height path with a partial or complete failed cycle.
    for x in product(range(4), repeat=4):
        if sum(x) > 3:
            continue
        a = [16 * (1 + v) for v in x]
        for mask in range(15):
            yield "arbitrary_exclusions", case("step", a, [7, -3, -9, 5], mask=mask)
        for r1 in range(8):
            _, z1 = explicit(a, zero, r1)
            for r2 in range(8):
                _, z = explicit(a, z1, r2)
                for r3 in range(8):
                    yield "three_height_grid", case("replay", a, z, h=3, r=r3)
    rng = random.Random(271822)
    for n in (4, 7, 10, 13, 16):
        for c in (1, 2, 3, 4, 6, 20, 63, 64):
            for E in (1, 9, 20, 200, 4096):
                for q in range(12):
                    work = [rng.randrange(10000) for _ in range(n)]
                    a = [16] * n
                    if q % 3 == 0:
                        a[q % n] += 16 * c
                    elif q % 3 == 1:
                        for _ in range(16 * c):
                            a[rng.randrange(n)] += 1
                    z = [0] * n
                    for r in (n + q, 2 * n, 31, 0):
                        _, z = explicit(a, z, r)
                    for offset in (0, 1):
                        yield "phase", case("finish", a, z, c, work, E + offset, E)
                    yield "step", case("step", a, z, c, mask=rng.randrange(2**n - 1))
                    for r in (0, 1, n - 1, n, 128, 129, rng.randrange(130, 310)):
                        yield "ordinary_rounds", case("replay", a, z, c, h=5, E=E, r=r)
                    for r in (2**30 + q, 2**31 - 1):
                        yield "large_rounds", case("replay", a, z, c, h=5, E=E, r=r)
    # Use domain-edge values to verify integer range checks. No external inputs.
    lim = 2**63 - 1
    for c, work in ((1, [lim // 16, 0, 0, 0]), (1, [lim, 1, 0, 0]),
                    (64, [lim // 1024, 0, 0, 0]), (64, [lim // 1024 + 1, 0, 0, 0]),
                    (3, [-1, 0, 0, 0]), (0, zero), (65, zero)):
        yield "integer_edges", case("finish", ones, zero, c, work, 20)
    yield "integer_edges", case("replay", ones, zero, r=-1)


def verify(src, go, parent):
    rules, main = sources(src)
    go = shutil.which(go)
    check(go is not None, "install Go 1.26.5 or supply --go")
    go = Path(go).resolve()
    with tempfile.TemporaryDirectory(prefix="period-go-", dir=parent) as name:
        home = Path(name).resolve()
        tmp = home / "tmp"
        tmp.mkdir()
        env = {k: v for k, v in os.environ.items() if k.upper() in
               {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "GOROOT"}}
        env.update(HOME=str(home), USERPROFILE=str(home), TEMP=str(tmp), TMP=str(tmp),
                   TMPDIR=str(tmp), APPDATA=str(home), LOCALAPPDATA=str(home),
                   GOENV="off", GOWORK="off", GOTOOLCHAIN="local", GOCACHE=str(home / "cache"),
                   GOPATH=str(home / "gp"), GOMODCACHE=str(home / "modules"), GOPROXY="off",
                   CGO_ENABLED="0", GOMAXPROCS="3", GOFLAGS="-buildvcs=false")
        v = run([go, "version"], home, env).decode().split()[2]
        check(v == "go1.26.5", "use Go 1.26.5")
        (home / "go.mod").write_bytes(b"module github.com/cometbft/cometbft\n\ngo 1.26.5\n")
        (home / "docket").mkdir()
        (home / "docket/rules.go").write_bytes(rules.encode())
        (home / "main.go").write_bytes(main.encode())
        exe = home / ("check.exe" if os.name == "nt" else "check")
        run([go, "build", "-mod=readonly", "-trimpath", "-o", exe, "."], home, env, timeout=240)
        digest_in = sha256()
        digest_out = sha256()
        counts = Counter()
        rejected = Counter()

        def batch(records):
            payload = json.dumps([d for _, d in records], separators=(",", ":")).encode()
            got = run([exe], home, env, payload)
            digest_in.update(payload)
            digest_out.update(got)
            values = json.loads(got)
            check(len(values) == len(records), "truncated output")
            for (label, x), seen in zip(records, values):
                expected = oracle(x)
                check(seen == expected, repr((label, x, expected, seen)))
                counts[label] += 1
                if seen is None:
                    rejected[label] += 1

        records = []
        for test in cases():
            records.append(test)
            if len(records) == 1024:
                batch(records)
                records = []
        if records:
            batch(records)
        check(rejected == {"integer_edges": 6}, "unexpected rejection count")
        return dict(version=3, resolution=16, Go=v, source_sha256_lf=SOURCE, cases=counts,
                    inputs_sha256=digest_in.hexdigest(), outputs_sha256=digest_out.hexdigest(),
                    matched=sum(counts.values()), expected_rejections=rejected)


def main():
    ap = ArgumentParser(description=__doc__)
    ap.add_argument("src", type=Path, help="reconstructed root containing code/ and external/")
    ap.add_argument("--go", default="go", help="Go tool executable")
    ap.add_argument("--work", type=Path, help="parent directory for disposable build files")
    ap.add_argument("--verify", type=Path, help="compare with saved JSON")
    opt = ap.parse_args()
    result = verify(opt.src.resolve(), opt.go, opt.work)
    if opt.verify:
        check(result == json.loads(opt.verify.read_bytes()), "recomputed result differs")
        print(f"Go parity confirmed for {result['matched']} cases, including expected rejections.")
    else:
        print(json.dumps(result, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()

