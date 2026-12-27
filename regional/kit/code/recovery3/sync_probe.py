"""Single-validator interruption. Resolve native block sync before reentry.
The first post-handshake consensus height can exceed 6. Keep the entire chain
through a subsequent vote and a second common decision, at least height 9.
"""
from pathlib import Path
import argparse, json, tempfile, time, base64, gzip
from run import need, sha, enc, decode, endpoint, clock
from diagnostic import Probe

class Catchup(Probe):
    def barrier(self,i,point,h,r):
        def entered():
            return any(v['event']=='barrier-open' and v['h']>=h for v in self.events(i))
        self.await_(entered,30)
        at=next(v for v in self.events(i) if v['event']=='barrier-open' and v['h']>=h)
        self.note('entered',node=i,height=at['h'],round=at['r'])
        def signed():return any(v['event']=='signed' and v['h']>=at['h'] for v in self.events(i))
        self.await_(signed,30)
        first=next(v for v in self.events(i) if v['event']=='signed' and v['h']>=at['h'])
        self.note('voted',node=i,height=first['h'],round=first['r'])
        self.limit=max(9,first['h']+1)
    def exercise(self):
        self.waitheight(2);self.perform();self.waitheight(self.limit,60)
    def save(self):
        states=[];blocks=[];tips=[];commits=[]
        for ip in self.ips:
            tips.append([endpoint(ip,'block',height=str(h))['block_id']['hash'] for h in range(1,self.limit+1)])
        need(all(t==tips[0] for t in tips),'different native block IDs')
        for h in range(1,self.limit+1):
            ip=self.ips[0]
            block=endpoint(ip,'block',height=str(h))
            blocks.append(block)
            commits.append(endpoint(ip,'commit',height=str(h))['signed_header']['commit'])
            attrs=endpoint(ip,'block_results',height=str(h))['finalize_block_events']
            state=[e for e in attrs if e['type']=='accuchain.scheduler.v1']
            need(len(state)==1,'no state commitment')
            raw=base64.b64decode(state[0]['attributes'][0]['value']);states.append(raw.decode())
            txs=block['block']['data']['txs']
            need(sha(raw).upper()==json.loads(base64.b64decode(txs[-1]))['app_hash'],'wrong marker')
        roots=[]
        for ip in self.ips:
            chain=[]
            for h in range(1,self.limit+1):
                e=endpoint(ip,'block_results',height=str(h))['finalize_block_events']
                rows=[u for u in e if u['type']=='accuchain.scheduler.v1']
                need(len(rows)==1,'missing scheduler event')
                b=base64.b64decode(rows[0]['attributes'][0]['value'],validate=True)
                need(states[h-1].encode()==b,'different peer state')
                chain.append(sha(b).upper())
            roots.append(chain)
        proof=json.loads(base64.b64decode(blocks[4]['block']['data']['txs'][0]))
        self.note('target',creation=len(proof['Path']),decision=int(commits[4]['round']))
        need(len(proof['Path'])==self.fail,'unexpected creation path')
        data=dict(version='T-1',n=self.n,case=self.case,genesis=self.gen['validators'],rules=decode(self.home/'t/rules.json'),
           target=self.target,cut=self.cut,roots=roots,plans=self.plans,states=states,blocks=blocks,commits=commits,tips=tips,
           actions=self.actions,events=[[e for e in self.events(i) if e["h"]<=self.limit] for i in range(self.n)])
        self.out.write_bytes(gzip.compress(enc(data),compresslevel=6,mtime=0))
        print(json.dumps(dict(case=self.case,n=self.n,h=self.limit,creation=len(proof['Path']),commit=int(commits[4]['round']),elapsed=round(clock()-self.start,2))),flush=True)
def main(a):
    out=a.output.resolve();root=a.build.resolve();out.mkdir(parents=True,exist_ok=False)
    scratch=root/'trials';scratch.mkdir(exist_ok=True)
    m=json.loads((root/'manifest.json').read_bytes())
    for f,w in m['binaries'].items():need(sha((root/'bin'/f).read_bytes())==w,'binary hash')
    cases=[(4,'one-held',0),(7,'one-held',0)]
    plan=[[n,'after-finalize',k+d] for k in range(1,a.repeat+1) for n,_,d in cases]
    modes=[mode for _ in range(a.repeat) for _,mode,_ in cases]
    (out/'plan.json').write_bytes(enc(dict(matrix=plan,modes=modes,profile='T-1',build=m,runner=sha(Path(__file__).with_name('run.py').read_bytes()),parent=sha(Path(__file__).with_name('diagnostic.py').read_bytes()),probe=sha(Path(__file__).read_bytes()))))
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
    p.add_argument('--repeat',type=int,default=6)
    main(p.parse_args())
