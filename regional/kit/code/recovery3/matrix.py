"""Declared replication matrix. Each cell gets a new genesis and signed key set.
Any interruption is journaled. Never reuse a partial result as a fresh replicate.
"""
from pathlib import Path
import argparse,sys,json,time,traceback
from run import run,need,sha,enc
matrix={4:["baseline","one","cycle","two-cycles","weighted","no-quorum","post-timeout","offline","lock","signed","cert-crash","reproposal","late","reproposal-crash","lock-conflict","after-store","after-finalize","after-commit","no-guard","bad-guard","wrong-hrs","no-wal","bad-wal","bad-prefix"],7:["baseline","one","cycle","weighted","no-quorum","post-timeout","offline","lock","signed","cert-crash","after-commit","bad-prefix"]}
def main(a):
    out=a.output.resolve();root=a.build.resolve();out.mkdir(parents=True,exist_ok=False)
    plan=[[n,c,k] for k in range(1,a.repeat+1) for n in (4,7) for c in matrix[n]]
    m=json.loads((root/'manifest.json').read_bytes())
    for f,w in m['binaries'].items():need(sha((root/'bin'/f).read_bytes())==w,'binary hash')
    (out/'plan.json').write_bytes(enc(dict(matrix=plan,profile='T-1',build=m,runner=sha(Path(__file__).with_name('run.py').read_bytes()))))
    failures=0
    with (out/'runs.ndjson').open('xb',buffering=0) as log:
        for n,case,k in plan:
            f=out/f'{n}_{case}_{k}.json.gz';stamp=time.monotonic()
            row=dict(n=n,case=case,rep=k,file=f.name)
            try:
                run(root,f,case,n)
                row.update(status='ok',sha256=sha(f.read_bytes()))
            except Exception as e:
                failures+=1
                print('FAILED',case,n,k,type(e).__name__,str(e)[:150],flush=True)
                row.update(status='failed',exception=type(e).__name__)
            row.update(seconds=round(time.monotonic()-stamp,3))
            log.write(enc(row)+b'\n')
    print(len(plan),'attempts,',failures,'failures',flush=True)
    if failures:raise SystemExit(1)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('build',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--repeat',type=int,default=3)
    main(p.parse_args())
