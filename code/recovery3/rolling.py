"""Uninstrumented rolling termination under live consensus. Timing is external.
Each fresh chain loses one validator and ABCI process at a time. No test gates,
no forced block or application state, no lab trace, no repaired or copied files.
"""
import argparse,tempfile,json,os,subprocess,time,base64,gzip,random,http.client
from pathlib import Path
import run
from run import Trial,sha,need,enc,decode,endpoint,clock
def schedule(n,rep):
    rng=random.Random(81719+rep*101+n)
    seq=[]
    for lap in range(2):
        order=list(range(n));rng.shuffle(order)
        for i in order:seq.append([i,rng.randrange(0,430)])
    return seq
class Rolling(Trial):
    def launch(self,i,app=False):
        k=('app' if app else 'val')+str(i)
        need(k not in self.handles or self.handles[k].poll() is not None,'process already running')
        args=([self.bin/'accuchain-app.exe','--listen','tcp://'+self.ips[i]+':26658','--state-dir',f'data{i}','--policy-config','p/policy-public.json'] if app else [self.bin/'recovery.exe','--home',f'net/node{i}','start','--log_level','error'])
        env=dict(self.base,DOCKET_RULES=str(self.home/'t/rules.json'))
        if not app:env.update(DOCKET_LOCAL=str(self.local(i)))
        p=self.home/(k+'-'+str(len(self.files))+'.log');log=p.open('xb')
        self.logs[k]=p;self.files.append(log)
        self.handles[k]=subprocess.Popen(args,cwd=self.home,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    def exercise(self,s):
        self.cuts=[];self.limit=5
        for i,delay in s:
            self.waitheight(self.limit,50);time.sleep(delay/1000)
            self.interrupt(i)
            past=max(self.limit,int(self.cut['pv']['height']),self.cut['guard']['Head']['Height'],self.cut['committed'])
            def others():
                try:return min(int(endpoint(ip,'status')['sync_info']['latest_block_height']) for j,ip in enumerate(self.ips) if j!=i)>=past+2
                except (OSError,http.client.HTTPException,RuntimeError):return False
            self.await_(others,45,skip=('val'+str(i),'app'+str(i)))
            self.note('absent-through',h=past+2,node=i)
            self.restart(i)
            def voted():
                lo=min(self.heights())
                for h in range(past+3,lo):
                    ss=endpoint(self.ips[0],'commit',height=str(h))['signed_header']['commit']['signatures']
                    if any(v['block_id_flag']==2 and v['validator_address']==self.ids[i] for v in ss):
                        self.voted=h;return True
                return False
            self.await_(voted,55)
            self.cuts.append(dict(peer=i,delay=delay,start=self.limit,absent=past+2,voted=self.voted,cut=self.cut))
            self.note('returned',h=self.voted,node=i)
            print('restart',self.n,len(self.cuts),i,self.limit,past+2,self.voted,flush=True)
            self.limit=self.voted+2
        self.waitheight(self.limit,50)
        need(all(not self.events(i) for i in range(self.n)),'lab must be disabled')
        self.cut=None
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
        need(len(self.cuts)==2*self.n,'missing rotation')
        self.note('rpc',calls=run.calls,created=run.opened,reconnections=run.retried)
        data=dict(version='T-1',n=self.n,case=self.case,genesis=self.gen['validators'],rules=decode(self.home/'t/rules.json'),
           target=self.target,cut=None,rolling=self.cuts,roots=roots,plans=self.plans,states=states,blocks=blocks,commits=commits,tips=tips,
           actions=self.actions,events=[[e for e in self.events(i) if e["h"]<=self.limit] for i in range(self.n)])
        self.out.write_bytes(gzip.compress(enc(data),compresslevel=6,mtime=0))
        print(json.dumps(dict(case=self.case,n=self.n,h=self.limit,creation=len(proof['Path']),commit=int(commits[4]['round']),elapsed=round(clock()-self.start,2))),flush=True)
def main(a):
    out=a.output.resolve();root=a.build.resolve();out.mkdir(parents=True,exist_ok=False)
    s=root/'trials';s.mkdir(exist_ok=True)
    m=decode(root/'manifest.json')
    for f,w in m['binaries'].items():need(sha((root/'bin'/f).read_bytes())==w,'binary hash')
    plan=[[n,'rolling',k] for k in range(1,a.repeat+1) for n in a.n]
    scripts={f:sha(Path(__file__).with_name(f).read_bytes()) for f in ['run.py','rolling.py']}
    (out/'plan.json').write_bytes(enc(dict(matrix=plan,profile='T-2' if a.intermediate else 'T-3',build=m,runner=scripts['run.py'],scripts=scripts,
        schedule=[schedule(n,k) for n,_,k in plan])))
    failures=0
    with (out/'runs.ndjson').open('xb',buffering=0) as log:
        for n,case,rep in plan:
            f=out/f'{n}_{case}_{rep}.json.gz';stamp=clock();row=dict(n=n,case=case,rep=rep,file=f.name)
            with tempfile.TemporaryDirectory(dir=s,prefix='roll-') as tmp:
                t=Rolling(root/'bin',f,case,n,Path(tmp))
                t.ips=['127.0.6.'+str(i+1) for i in range(n)]
                try:
                    t.setup();t.up();t.exercise(schedule(n,rep));t.save()
                    row.update(status='ok',sha256=sha(f.read_bytes()))
                except Exception as e:
                    failures+=1
                    print('FAILED',case,n,rep,type(e).__name__,str(e)[:160],flush=True)
                    t.diagnostics()
                    row.update(status='failed',exception=type(e).__name__,actions=t.actions)
                finally:t.close()
            row.update(seconds=round(clock()-stamp,3))
            log.write(enc(row)+b'\n')
    print(len(plan),'chains,',failures,'failures',flush=True)
    if failures:raise SystemExit(1)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('build',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--repeat',type=int,default=3);p.add_argument('--n',nargs='+',type=int,choices=[4,7],default=[4,7])
    p.add_argument('--intermediate',action='store_true')
    main(p.parse_args())
