"""Mixed precommits with f+1 locks and f nils. Halt the remaining f
validators, then simultaneously restart the q participants from their own
directories. No signatures or certified paths are injected.
"""
import argparse,base64,gzip,json,time,tempfile,http.client
from pathlib import Path
from run import Trial,sha,enc,decode,endpoint,gates,need

class Cohort(Trial):
    def configure(self):
        super().configure()
        f=(self.n-1)//3
        k=4%self.n
        slots=self.order[k:]+self.order[:k]
        self.H=slots[:f+1];self.W=slots[f+1:2*f+1];self.S=slots[2*f+1:]
        self.live=self.H+self.W;self.target=self.H[0]
        for i in self.S:
            for p in ('defer-proposal','defer-parts'):
                self.plans[i].append(gates(p,5,0,'defer'))
        for i in self.W+self.S:
            self.plans[i].append(gates('defer-prevote-'+self.ids[self.H[0]],5,0,'defer'))
        for i in self.live:
            for j in self.S:self.plans[i].append(gates('defer-precommit-'+self.ids[j],5,0,'defer'))
        for p in self.plans:p.append(gates('before-publish'))
    def perform(self):
        self.await_(lambda:all(self.hit(i,'before-publish') for i in self.live),32)
        self.note('held',point='before-publish',holders=self.H,delayed=self.W,absent=self.S)
        for i in self.S:
            self.stop(i);self.stop(i,True)
        cuts=[]
        for i in self.live:
            self.interrupt(i);cuts.append(self.cut);self.cut=None
        for i,z in zip(self.live,cuts):
            a=z['guard']['Head']['Entries'][-1]
            need(a['Kind']=='timeout' and a['Height']==5 and a['Round']==0,'wrong terminal step')
            need(bool(a['Lock'])==(i in self.H),'wrong split')
        self.note('all-stopped',sealed=cuts)
        for i in range(self.n):
            need(not (self.local(i)/'share-5-0.json').exists(),'premature share')
            # Remove only external injection instructions. Durable consensus
            # and signing state are never edited.
            next_plan=[gates('proof-ready',5,1)] if self.pause_proof and i in self.live else []
            (self.lab(i)/'plan.json').write_bytes(enc(next_plan))
        for i in self.live:self.launch(i,True)
        time.sleep(.30)
        for i in self.live:self.launch(i)
        self.note('reconnected',members=self.live)
        skip=tuple(k+str(i)for i in self.S for k in ('app','val'))
        def healthy():
            for j in self.live:
                for z in self.events(j):
                    if z['event']=='intent-collision':
                        raise RuntimeError('guard rejected different '+z['data'][0]['Kind']+' intent')
        if self.pause_proof:
            def arrived():
                healthy()
                return all(self.hit(j,'proof-ready') for j in self.live)
            self.await_(arrived,18,skip=skip)
            self.note('proof-held')
            time.sleep(1.6)
            healthy()
            for j in self.live:self.release(j,'proof-ready')
            self.note('proof-released')
        def committed():
            healthy()
            try:return min(int(endpoint(self.ips[i],'status')['sync_info']['latest_block_height']) for i in self.live)>=5
            except (OSError,http.client.HTTPException,RuntimeError):return False
        self.await_(committed,55,skip=skip)
        self.note('decided-before-return',h=5,members=self.live)
        for i in self.S:self.restart(i)
    def report(self):
        return dict(actions=self.actions,genesis=self.gen['validators'],rules=decode(self.home/'t/rules.json'),
            collisions=[dict(i=i,row=e) for i in range(self.n) for e in self.events(i) if e['event']=='intent-collision'],
            shares=[i for i in range(self.n) if (self.local(i)/'share-5-0.json').exists()],
            held=[i for i in range(self.n) if self.hit(i,'before-publish')],
            tails=[[[v['event'],v['h'],v['r']] for v in self.events(i)[-14:]]for i in range(self.n)])
def main(a):
    out=a.output.resolve();root=a.build.resolve();out.mkdir(parents=True,exist_ok=False)
    scratch=root/'trials';scratch.mkdir(exist_ok=True)
    m=json.loads((root/'manifest.json').read_bytes())
    for f,w in m['binaries'].items():need(sha((root/'bin'/f).read_bytes())==w,'binary hash')
    plan=[[n,c,k] for k in range(1,a.repeat+1) for n in a.n for c in ['mixed-cohort']]
    scripts={f:sha(Path(__file__).with_name(f).read_bytes()) for f in ['run.py','cohort.py']}
    (out/'plan.json').write_bytes(enc(dict(matrix=plan,profile=a.tag,pause_proof=a.pause_proof,build=m,runner=scripts['run.py'],scripts=scripts)))
    failures=0
    with (out/'runs.ndjson').open('xb',buffering=0) as log:
        for n,case,k in plan:
            f=out/f'{n}_{case}_{k}.json.gz';stamp=time.monotonic()
            row=dict(n=n,case=case,rep=k,file=f.name)
            with tempfile.TemporaryDirectory(dir=scratch,prefix='cohort-') as tmp:
                t=Cohort(root/'bin',f,case,n,Path(tmp))
                t.pause_proof=a.pause_proof
                t.ips=['127.0.7.'+str(i+1) for i in range(n)]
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
    p.add_argument('--pause-proof',action='store_true')
    p.add_argument('--tag',default='T-3')
    p.add_argument('--repeat',type=int,default=3)
    p.add_argument('--n',nargs='+',type=int,choices=[4,7],default=[4,7])
    main(p.parse_args())
