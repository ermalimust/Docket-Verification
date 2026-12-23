"""Same delayed re-entry class as sync_probe.py. The manifest identifies
the frozen build separately from the 'T-1' archive wire format.
"""
from pathlib import Path
import argparse,sys,time,json,tempfile
code=Path(__file__).resolve().parents[1]/'recovery3'
sys.path.insert(0,str(code))
from sync_probe import Catchup
from run import sha,enc,need

def main(a):
    out=a.output.resolve();root=a.build.resolve();out.mkdir(parents=True,exist_ok=False)
    scratch=root/'trials';scratch.mkdir(exist_ok=True)
    m=json.loads((root/'manifest.json').read_bytes())
    for f,w in m['binaries'].items():need(sha((root/'bin'/f).read_bytes())==w,'binary hash')
    cases=[(4,'one-held',0),(7,'one-held',0)]
    plan=[[n,'after-finalize',k+d] for k in range(1,a.repeat+1) for n,_,d in cases]
    modes=[mode for _ in range(a.repeat) for _,mode,_ in cases]
    files={k:sha((code/k).read_bytes())for k in ['run.py','sync_probe.py','diagnostic.py']}
    frozen=json.loads(a.freeze.read_bytes())
    need(m==frozen['build'] and all(h==frozen['files'][k]for k,h in files.items()),'not frozen')
    (out/'plan.json').write_bytes(enc(dict(matrix=plan,modes=modes,profile='T-3',build=m,runner=files['run.py'],scripts=files,probe=sha(Path(__file__).read_bytes()))))
    failures=0
    with (out/'runs.ndjson').open('xb',buffering=0) as log:
        for (n,case,k),mode in zip(plan,modes):
            f=out/f'{n}_{case}_{k}.json.gz';stamp=time.monotonic()
            row=dict(n=n,case=case,rep=k,file=f.name,mode=mode)
            with tempfile.TemporaryDirectory(dir=scratch,prefix='catchup-') as tmp:
                t=Catchup(root/'bin',f,case,n,Path(tmp));t.mode=mode
                t.ips=['127.0.4.'+str(i+1) for i in range(n)]
                try:
                    t.setup();t.up();t.exercise();t.save()
                    row.update(status='ok',sha256=sha(f.read_bytes()))
                except Exception as e:
                    failures+=1
                    print('FAILED',mode,n,k,type(e).__name__,str(e)[:150],flush=True)
                    t.diagnostics()
                    row.update(status='failed',exception=type(e).__name__,diagnosis=t.report())
                finally:t.close()
            row.update(seconds=round(time.monotonic()-stamp,3))
            log.write(enc(row)+b'\n')
    print(len(plan),'attempts,',failures,'failures',flush=True)
    if failures:raise SystemExit(1)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('build',type=Path);p.add_argument('output',type=Path)
    p.add_argument('freeze',type=Path)
    p.add_argument('--repeat',type=int,default=6)
    main(p.parse_args())
