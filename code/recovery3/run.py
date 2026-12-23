"""Disposable, independent localhost CometBFT processes. No persistent testnet.
Example: python run.py <T build directory> <new output directory> --case baseline
"""
from pathlib import Path
import argparse,base64,hashlib,http.client,json,os,re,socket,subprocess,tempfile,time,gzip,shutil,sys
from contextlib import ExitStack
clock=time.perf_counter
def need(b,s):
    if not b:raise RuntimeError(s)
def sha(b):return hashlib.sha256(b).hexdigest()
def enc(x):return json.dumps(x,separators=(',',':')).encode()
def decode(p):return json.loads(p.read_bytes())
# One HTTP connection per observed peer. Never resubmit a transaction on
# transport failure. A read-only query may reconnect once after process loss.
pool={};calls=0;opened=0;retried=0
def detach(ip=None):
    for k in list(pool):
        if ip is None or k==ip:pool.pop(k).close()
def endpoint(ip,name,**params):
    global calls,opened,retried
    payload=enc(dict(jsonrpc='2.0',id=1,method=name,params=params))
    calls+=1
    for turn in range(2):
        if ip not in pool:pool[ip]=http.client.HTTPConnection(ip,26657,timeout=2);opened+=1
        c=pool[ip]
        try:
            c.request('POST','/',payload,{'Content-Type':'application/json','Connection':'keep-alive'})
            r=c.getresponse();data=json.loads(r.read())
            if 'result' not in data:raise RuntimeError('RPC '+name+' '+str(data.get('error'))[:150])
            return data['result']
        except (OSError,http.client.HTTPException):
            detach(ip)
            if turn or name not in ['status','block','commit','block_results']:raise
            retried+=1;time.sleep(.06)
def gates(point,h=5,r=0,action='pause',ID=None):
    return dict(Point=point,Action=action,ID=ID or point,Height=h,Round=r)
class Trial:
    def __init__(self,bins,out,case,n,home):
        global calls,opened,retried
        detach();calls=opened=retried=0
        self.bin=bins;self.out=out;self.case=case;self.n=n;self.home=home
        self.ips=['127.0.1.'+str(i+1) for i in range(n)]
        self.base={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','TEMP','TMP','COMSPEC','PATHEXT','USERPROFILE','LOCALAPPDATA','PATH'}}
        self.handles={};self.files=[];self.logs={};self.plans=[[] for _ in self.ips]
        self.actions=[];self.cut=None;self.start=clock()
    def note(self,what,**values):
        self.actions.append(dict(at_ms=round((clock()-self.start)*1000,2),action=what,**values))
    def call(self,*args):
        a=subprocess.run([str(self.bin/(args[0]+'.exe')),*args[1:]],cwd=self.home,env=self.base,capture_output=True,timeout=90)
        need(a.returncode==0,'failed helper '+args[0]+': '+a.stderr.decode(errors='replace')[-250:]);return a.stdout
    def local(self,i):return self.home/f't/{i}'
    def lab(self,i):return self.home/f'g{i}'
    def node(self,i):return self.home/f'net/node{i}'
    def events(self,i):
        p=self.lab(i)/'events.ndjson'
        if not p.exists():return []
        data=p.read_bytes().split(b'\n')
        return [json.loads(b) for b in data[:-1] if b]
    def setup(self):
        with ExitStack() as s:
            for ip in self.ips:
                for port in [26656,26657,26658,26659]:
                    sock=s.enter_context(socket.socket())
                    if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):sock.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
                    sock.bind((ip,port))
        self.call('native','--home','cli','testnet','--v',str(self.n),'--n','0','--o','net','--populate-persistent-peers','--starting-ip-address',self.ips[0])
        self.call('policytool','keygen','--out-dir','p')
        self.gen=decode(self.node(0)/'config/genesis.json')
        vals=self.gen['validators'];self.ids=[v['address'] for v in vals];self.order=sorted(range(self.n),key=self.ids.__getitem__)
        need(len(set(self.ids))==self.n,'genesis members')
        public={'Chain':self.gen['chain_id'],'Nodes':[dict(Address=v['address'],Power=v['power'],Host=self.ips[i]+':26659') for i,v in enumerate(vals)]}
        (self.home/'public.json').write_bytes(enc(public))
        self.call('keys','public.json','t')
        self.call('control','--dir','p','--mode','generate','--subjects',','.join([self.ids[0]]*3+self.ids[1:]),'--n','12')
        self.inputs=(self.home/'p/input.ndjson').read_bytes().splitlines()
        self.configure()
        for i,ip in enumerate(self.ips):
            conf=self.node(i)/'config/config.toml'
            txt=conf.read_text().replace('tcp://127.0.0.1:26658','tcp://'+ip+':26658').replace('tcp://127.0.0.1:26657','tcp://'+ip+':26657').replace('tcp://0.0.0.0:26656','tcp://'+ip+':26656')
            opts={'timeout_commit':'"230ms"','timeout_propose':'"950ms"','timeout_prevote':'"450ms"','timeout_precommit':'"380ms"','timeout_propose_delta':'"50ms"','timeout_prevote_delta':'"50ms"','timeout_precommit_delta':'"50ms"','pex':'false','discard_abci_responses':'false'}
            for k,v in opts.items():
                txt,count=re.subn(r'(?m)^'+k+r' = .+$',k+' = '+v,txt)
                need(count==1,'bad config field '+k)
            need('tcp://0.0.0.0:' not in txt and 'seeds = ""' in txt and 'upnp = true' not in txt,'nonlocal binding')
            conf.write_text(txt,encoding='utf8');self.lab(i).mkdir()
            (self.lab(i)/'plan.json').write_bytes(enc(self.plans[i]))
        self.note('setup',profile=opts)
    def launch(self,i,app=False):
        k=('app' if app else 'val')+str(i)
        need(k not in self.handles or self.handles[k].poll() is not None,'process already running')
        args=([self.bin/'accuchain-app.exe','--listen','tcp://'+self.ips[i]+':26658','--state-dir',f'data{i}','--policy-config','p/policy-public.json'] if app else [self.bin/'recovery.exe','--home',f'net/node{i}','start','--log_level','error'])
        env=dict(self.base,DOCKET_RULES=str(self.home/'t/rules.json'))
        if not app:env.update(DOCKET_LOCAL=str(self.local(i)),DOCKET_LAB=str(self.lab(i)))
        p=self.home/(k+'-'+str(len(self.files))+'.log');log=p.open('xb')
        self.logs[k]=p;self.files.append(log)
        self.handles[k]=subprocess.Popen(args,cwd=self.home,env=env,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    def up(self):
        for i in range(self.n):self.launch(i,True)
        time.sleep(.25)
        for i in range(self.n):self.launch(i)
        self.note('started')
    def stop(self,i,app=False):
        if not app:detach(self.ips[i])
        k=('app' if app else 'val')+str(i);p=self.handles[k]
        need(p.poll() is None,'already offline '+k);p.kill();p.wait(timeout=10)
        self.note('terminate',key=k)
    def close(self):
        detach()
        for p in reversed(list(self.handles.values())):
            if p.poll() is None:p.kill()
        for p in self.handles.values():p.wait(timeout=10)
        for f in self.files:f.close()
    def diagnostics(self):
        for k,path in self.logs.items():
            s=path.read_text(encoding='utf8',errors='replace').replace(str(self.home),'<trial>')
            lines=[line for line in s.splitlines() if any(t in line.lower() for t in ['panic:','failed to start','t signer','t recovery','t replay','consensus failure','no such host','failed to create','error:','startup','exit status'])]
            if lines:print(k,' | '.join(lines[-3:])[:490],flush=True)
        for i in range(self.n):
            print(i,[(e['event'],e['h'],e['r']) for e in self.events(i)[-7:]],flush=True)
    def hit(self,i,k):return (self.lab(i)/(k+'.hit')).exists()
    def release(self,i,k):
        (self.lab(i)/(k+'.release')).write_text('ok')
    def await_(self,fn,timeout=30,skip=()):
        deadline=clock()+timeout
        while clock()<deadline:
            for k,p in self.handles.items():
                if k not in skip:need(p.poll() is None,k+' stopped')
            if fn():return
            time.sleep(.04)
        raise RuntimeError('condition expired, '+self.case)
    def heights(self):
        try:return [int(endpoint(ip,'status')['sync_info']['latest_block_height']) for ip in self.ips]
        except (OSError,http.client.HTTPException,RuntimeError):return [-1]*self.n
    def waitheight(self,h,t=40):
        self.await_(lambda:min(self.heights())>=h,t);self.note('common',h=h)
    def configure(self):
        self.target=self.order[1]
        self.fail={'one':1,'cycle':self.n,'two-cycles':self.n*2,'weighted':self.n+1,'cert-crash':1,'no-quorum':1,'post-timeout':1,'bad-prefix':1}.get(self.case,0)
        for plan in self.plans:
            for j in range(self.fail):plan.append(gates('silent',5,j,'drop','drop-'+str(j)))
        if self.case=='offline':
            self.fail=1;self.target=self.order[(5-1)%self.n]
            self.plans[self.target].append(gates('silent',5,0,'pause','absent'))
        self.lockcase=self.case in {'lock','signed','cert-crash','no-wal','no-guard','bad-guard','bad-prefix','wrong-hrs','bad-wal','reproposal-crash','lock-conflict'}
        self.negative=self.case in {'no-wal','no-guard','bad-guard','bad-prefix','wrong-hrs','bad-wal'}
        self.after=self.case in {'after-store','after-finalize','after-commit'}
        self.round=self.fail
        self.mixed=self.case in {'reproposal','late','reproposal-crash','lock-conflict'}
        if self.mixed:
            need(self.n==4,'mixed layout expects 4')
            a,b,c,d=self.order
            for name in ['defer-proposal','defer-parts']:
                self.plans[d].append(gates(name,5,0,'defer'))
            for i in ([d] if self.case=='late' else [b,d] if self.case=='lock-conflict' else [c,d]):
                self.plans[i].append(gates('defer-prevote-'+self.ids[a],5,0,'defer'))
            if self.case=='late':
                for i,j in [(a,b),(b,c),(c,a),(d,a)]:self.plans[i].append(gates('defer-precommit-'+self.ids[j],5,0,'defer'))
            if self.case=='lock-conflict':self.target=c
            if self.case=='reproposal-crash':
                self.target=b
                self.round=1
        if self.lockcase:
            self.point='locked-before-sign' if self.case=='lock' else 'signed-unsent'
            for j,plan in enumerate(self.plans):
                if self.case!='lock-conflict' or j in [a,c]:plan.append(gates(self.point,5,self.round))
        elif self.after:
            self.point=self.case
            for plan in self.plans:plan.append(gates(self.case,5,0 if self.case=='after-store' else -1))
        elif self.case in {'no-quorum','post-timeout'}:
            if self.case=='post-timeout':
                for plan in self.plans:plan.append(gates('before-publish'))
            else:
                for i in self.order[:(self.n-1)//3+1]:self.plans[i].append(gates('before-publish'))
    def restart(self,i):
        self.launch(i,True);time.sleep(.3);self.launch(i);self.note('restart',node=i)
    def interrupt(self,i):
        self.stop(i);self.stop(i,True)
        data=self.node(i)/'data'
        pv=decode(data/'priv_validator_state.json')
        self.cut=dict(guard=decode(self.local(i)/'head.json'),pv={k:pv.get(k) for k in ['height','round','step','signature','signbytes']},
            wal_sha256=sha((data/'cs.wal/wal').read_bytes()),committed=decode(self.home/f'data{i}/accuchain-app-state.json')['height'])
    def barrier(self,i,point,h,r):
        want='barrier-open' if point.startswith('after-') else 'resume-vote' if point!='before-publish' else 'barrier-open'
        def found():return any(e['event']==want and e['h']==h and e['r']==r for e in self.events(i))
        self.await_(found,25);self.note('admitted',node=i,height=h,round=r)
    def invalid(self,i):
        wal=self.node(i)/'data/cs.wal/wal'
        g=self.local(i)/'head.json'
        if self.case=='no-wal':file=wal;value=b''
        if self.case=='bad-wal':file=wal;value=wal.read_bytes()[:-6]
        if self.case=='bad-guard':file=g;value=g.read_bytes().replace(b'"Epoch":"',b'"Epoch":"0',1)
        if self.case=='no-guard':file=g;value=None
        if self.case=='bad-prefix':file=self.local(i)/'path-5-1.json';value=file.read_bytes().replace(b'"Slot":0',b'"Slot":1',1)
        if self.case=='wrong-hrs':
            file=self.node(i)/'data/priv_validator_state.json';x=decode(file);x['round']=x['round']+1;value=enc(x)
        raw=file.read_bytes();need(raw!=value,'negative injection unchanged')
        if value==None:file.rename(file.with_suffix('.preserved'))
        else:file.write_bytes(value)
        signer=self.node(i)/'data/priv_validator_state.json';before=sha(signer.read_bytes())
        prior=len(self.events(i));self.restart(i)
        key='val'+str(i)
        def rejected():return self.handles[key].poll() is not None
        self.await_(rejected,22,skip=(key,))
        text=self.logs[key].read_text(errors='replace')
        hits=[v for v in ['T recovery barrier','T signer admission','T replay stopped','T replay divergence','wrong timeout body','non-canonical value','unexpected EOF','invalid character','could not start consensus state'] if v.lower() in text.lower()]
        need(hits,'no explicit rejection reason')
        delta=self.events(i)[prior:]
        need(not any(e['event'] in {'intent','signed','barrier-open','envelope','expiry'} for e in delta),'signed despite fault')
        need(sha(signer.read_bytes())==before,'signer changed during quarantine')
        self.note('quarantined',node=i,reasons=hits,observations=len(delta),status=self.handles[key].returncode,
            original_sha256=sha(raw),fault_sha256=sha(value) if value is not None else None,signer_unchanged=True)
        self.stop(i,True)
        if value==None:file.with_suffix('.preserved').replace(file)
        else:file.write_bytes(raw)
        need(file.read_bytes()==raw,'restoration')
        self.note('restore-identical',node=i)
    def perform(self):
        i=self.target
        if self.case=='offline':
            self.await_(lambda:self.hit(i,'absent'))
            self.interrupt(i)
            def progressed():
                try:return min(int(endpoint(ip,'status')['sync_info']['latest_block_height']) for j,ip in enumerate(self.ips) if j!=i)>=6
                except (OSError,http.client.HTTPException,RuntimeError):return False
            self.await_(progressed,25,skip=('val'+str(i),'app'+str(i)))
            self.note('absent-through',h=6,node=i);self.restart(i)
        if self.lockcase or self.after:
            self.await_(lambda:all(self.hit(j,self.point) for j in range(self.n) if any(p['Point']==self.point for p in self.plans[j])),25)
            self.note('held',point=self.point,node=i)
            self.interrupt(i)
            if self.negative:self.invalid(i)
            self.restart(i)
            self.barrier(i,self.point,6 if self.after else 5,0 if self.after else self.round)
            for j in range(self.n):self.release(j,self.point)
            self.note('release',point=self.point)
        if self.case in {'no-quorum','post-timeout'}:
            part=[j for j in range(self.n) if any(e['Point']=='before-publish' for e in self.plans[j])]
            self.await_(lambda:all(self.hit(j,'before-publish') for j in part),22)
            if self.case=='post-timeout':
                self.interrupt(i);self.restart(i);self.barrier(i,'before-publish',5,0)
            else:
                time.sleep(1.5)
                visible=sum((self.local(j)/'share-5-0.json').is_file() for j in range(self.n))
                need(visible==self.n-len(part),'premature or missing timeout release')
                need(not any(e['event']=='advance' and e['h']==5 for j in range(self.n) for e in self.events(j)),'advanced without quorum')
                self.note('no-quorum',published=visible,interval_ms=1500)
            for j in part:self.release(j,'before-publish')
            self.note('release',point='before-publish')
    def exercise(self):
        self.waitheight(2)
        if self.case=='weighted':
            for tx in self.inputs[:7]:
                res=endpoint(self.ips[0],'broadcast_tx_sync',tx=base64.b64encode(tx).decode())
                need(res['code']==0,'claim rejected')
        self.perform()
        self.waitheight(9,60)
    def save(self):
        states=[];blocks=[];tips=[];commits=[]
        for ip in self.ips:
            tips.append([endpoint(ip,'block',height=str(h))['block_id']['hash'] for h in range(1,10)])
        need(all(t==tips[0] for t in tips),'different native block IDs')
        for h in range(1,10):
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
            for h in range(1,10):
                e=endpoint(ip,'block_results',height=str(h))['finalize_block_events']
                rows=[u for u in e if u['type']=='accuchain.scheduler.v1']
                need(len(rows)==1,'missing scheduler event')
                b=base64.b64decode(rows[0]['attributes'][0]['value'],validate=True)
                need(states[h-1].encode()==b,'different peer state')
                chain.append(sha(b).upper())
            roots.append(chain)
        proof=json.loads(base64.b64decode(blocks[4]['block']['data']['txs'][0]))
        self.note('target',creation=len(proof['Path']),decision=int(commits[4]['round']))
        self.note('rpc',calls=calls,created=opened,reconnections=retried)
        # Pausing every voter before its first vote can delay proposal gossip.
        # For that cut, verify the exact resumed prevote and record the actual
        # commit round. No lock or fixed round of decision is assumed.
        if self.case!='gap-prevote':
            need(len(proof['Path'])==self.fail,'unexpected creation path')
        data=dict(version='T-1',n=self.n,case=self.case,genesis=self.gen['validators'],rules=decode(self.home/'t/rules.json'),
           target=self.target,cut=self.cut,roots=roots,plans=self.plans,states=states,blocks=blocks,commits=commits,tips=tips,
           actions=self.actions,events=[[e for e in self.events(i) if e["h"]<=9] for i in range(self.n)])
        self.out.write_bytes(gzip.compress(enc(data),compresslevel=6,mtime=0))
        print(json.dumps(dict(case=self.case,n=self.n,h=9,creation=len(proof['Path']),commit=int(commits[4]['round']),elapsed=round(clock()-self.start,2))),flush=True)
def run(build,out,case,n):
    need(not out.exists(),'will not overwrite results')
    scratch=build/'trials';scratch.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=scratch,prefix='T-') as tmp:
        a=Trial(build/'bin',out,case,n,Path(tmp))
        try:
            a.setup();a.up();a.exercise();a.save()
        except Exception:
            a.diagnostics();raise
        finally:a.close()
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('build',type=Path);p.add_argument('out',type=Path)
    p.add_argument('--case',default='baseline');p.add_argument('--n',type=int,choices=[4,7],default=4);p.add_argument('--repeat',type=int,default=1)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False)
    for k in range(a.repeat):
        for case in a.case.split(','):
            need(case in set('baseline one cycle two-cycles weighted no-quorum post-timeout offline lock signed cert-crash reproposal late reproposal-crash lock-conflict after-store after-finalize after-commit no-guard bad-guard wrong-hrs no-wal bad-wal bad-prefix'.split()),'case name')
            run(a.build.resolve(),a.out/f'{a.n}_{case}_{k+1}.json.gz',case,a.n)
