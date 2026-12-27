"""Focused follow-up at the application execution / durable commit boundary.
No changes to validator or app binaries. Log the stage and gate set on expiry.
"""
from pathlib import Path
import argparse, json, tempfile, time
from run import Trial, need, sha, enc

class Probe(Trial):
    def configure(self):
        super().configure()
        if self.mode=='one-held':
            for j in range(self.n):
                if j!=self.target:self.plans[j]=[]
        self.note('scope',mode=self.mode)
    def perform(self):
        if self.mode=='all-held':return super().perform()
        i=self.target
        self.await_(lambda:self.hit(i,self.point),25)
        self.note('held',point=self.point,node=i)
        self.interrupt(i)
        from run import endpoint
        def advanced():
            try:return min(int(endpoint(ip,'status')['sync_info']['latest_block_height']) for j,ip in enumerate(self.ips) if j!=i)>=7
            except (OSError,RuntimeError):return False
        self.await_(advanced,30,skip=('val'+str(i),'app'+str(i)))
        self.note('absent-through',h=7,node=i)
        self.restart(i)
        self.barrier(i,self.point,6,0)
        self.release(i,self.point)
        self.note('release',point=self.point)
    def report(self):
        return dict(actions=self.actions,cut=self.cut is not None,
            gates=[self.hit(i,self.point) for i in range(self.n)] if hasattr(self,'point') else [],
            tails=[[[z['event'],z['h'],z['r']] for z in self.events(i)[-8:]] for i in range(self.n)])
def main(a):
    out=a.output.resolve();root=a.build.resolve();out.mkdir(parents=True,exist_ok=False)
    scratch=root/'trials';scratch.mkdir(exist_ok=True)
    m=json.loads((root/'manifest.json').read_bytes())
    for f,w in m['binaries'].items():need(sha((root/'bin'/f).read_bytes())==w,'binary hash')
    cases=[(4,'all-held',0),(4,'one-held',a.repeat),(7,'one-held',0)]
    plan=[[n,'after-finalize',k+d] for k in range(1,a.repeat+1) for n,_,d in cases]
    modes=[mode for _ in range(a.repeat) for _,mode,_ in cases]
    (out/'plan.json').write_bytes(enc(dict(matrix=plan,modes=modes,profile='T-1',build=m,runner=sha(Path(__file__).with_name('run.py').read_bytes()),probe=sha(Path(__file__).read_bytes()))))
    failures=0
    with (out/'runs.ndjson').open('xb',buffering=0) as log:
        for (n,case,k),mode in zip(plan,modes):
            f=out/f'{n}_{case}_{k}.json.gz';stamp=time.monotonic()
            row=dict(n=n,case=case,rep=k,file=f.name,mode=mode)
            with tempfile.TemporaryDirectory(dir=scratch,prefix='probe-') as tmp:
                t=Probe(root/'bin',f,case,n,Path(tmp));t.mode=mode
                t.ips=['127.0.3.'+str(i+1) for i in range(n)]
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
    p.add_argument('--repeat',type=int,default=6)
    main(p.parse_args())
