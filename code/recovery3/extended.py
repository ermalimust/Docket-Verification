"""Repeat the original matrix and add four gaps after a durable native input
but before its local intent. Stop one validator and ABCI process per cut.
"""
from pathlib import Path
import argparse, tempfile, time, json
from run import Trial, gates, sha, enc, need
from matrix import matrix

gaps={'gap-prevote':'prevote-before-intent','gap-lock':'lock-before-intent','gap-expiry':'timeout-before-intent','gap-path':'advance-before-intent'}
class Restart(Trial):
    def configure(self):
        super().configure()
        if self.case not in gaps:return
        self.point=gaps[self.case];self.fail=int(self.case in ('gap-expiry','gap-path'))
        self.round=int(self.case=='gap-path')
        self.target=self.order[(5-1)%self.n] if self.case=='gap-prevote' else self.order[-1]
        for plan in self.plans:
            if self.fail:plan.append(gates('silent',5,0,'drop','drop-0'))
            plan.append(gates(self.point,5,self.round))
    def perform(self):
        if self.case not in gaps:return super().perform()
        i=self.target
        self.await_(lambda:all(self.hit(j,self.point) for j in range(self.n)),30)
        self.note('held',point=self.point,node=i)
        self.interrupt(i);self.restart(i)
        self.await_(lambda:any(z['event']=='barrier-open' and z['h']==5 and z['r']==self.round for z in self.events(i)),30)
        self.note('admitted',node=i,height=5,round=self.round)
        if self.case in ('gap-prevote','gap-lock'):
            self.await_(lambda:any(z['event']=='resume-vote' and z['h']==5 for z in self.events(i)),10)
        for j in range(self.n):self.release(j,self.point)
        self.note('release',point=self.point)
    def report(self):
        return dict(actions=self.actions,cut=self.cut is not None,
            gates=[[z['ID'] for z in plan if self.hit(i,z['ID'])] for i,plan in enumerate(self.plans)],
            tails=[[[z['event'],z['h'],z['r']] for z in self.events(i)[-10:]] for i in range(self.n)])
def main(a):
    out=a.output.resolve();root=a.build.resolve();out.mkdir(parents=True,exist_ok=False)
    scratch=root/'trials';scratch.mkdir(exist_ok=True)
    m=json.loads((root/'manifest.json').read_bytes())
    for f,w in m['binaries'].items():need(sha((root/'bin'/f).read_bytes())==w,'binary hash')
    plan=[[n,c,k] for k in range(1,a.repeat+1) for n in a.n for c in ((matrix[n] if not a.gaps else [])+list(gaps))]
    scripts={f:sha(Path(__file__).with_name(f).read_bytes()) for f in ['run.py','matrix.py','extended.py']}
    (out/'plan.json').write_bytes(enc(dict(matrix=plan,profile='T-2' if a.intermediate else 'T-3',build=m,runner=scripts['run.py'],scripts=scripts)))
    failures=0
    with (out/'runs.ndjson').open('xb',buffering=0) as log:
        for n,case,k in plan:
            f=out/f'{n}_{case}_{k}.json.gz';stamp=time.monotonic()
            row=dict(n=n,case=case,rep=k,file=f.name)
            with tempfile.TemporaryDirectory(dir=scratch,prefix='cut-') as tmp:
                t=Restart(root/'bin',f,case,n,Path(tmp))
                t.ips=['127.0.5.'+str(i+1) for i in range(n)]
                try:
                    t.setup();t.up();t.exercise();t.save()
                    row.update(status='ok',sha256=sha(f.read_bytes()))
                except Exception as e:
                    failures+=1
                    print('FAILED',case,n,k,type(e).__name__,str(e)[:150],flush=True)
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
    p.add_argument('--repeat',type=int,default=3);p.add_argument('--gaps',action='store_true')
    p.add_argument('--n',nargs='+',type=int,choices=[4,7],default=[4,7])
    p.add_argument('--intermediate',action='store_true')
    main(p.parse_args())
