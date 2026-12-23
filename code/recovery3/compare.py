"""Four matched local arms P, A, D, T. No failures injected or lab hooks.
One disposable genesis per repetition, one new data directory per arm/rate.
Supply the old control bin and new T bin. The default is a balanced rotation.
"""
import argparse, base64, csv, hashlib, http.client, itertools, json, math, os, re
import shutil, socket, statistics as st, subprocess, tempfile, threading, time
from contextlib import ExitStack
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

clock=time.perf_counter
ips=['127.0.0.'+str(i+21) for i in range(4)]
def check(flag,msg):
    if not flag: raise RuntimeError(msg)
def pct(xs,q):
    return sorted(xs)[math.ceil(len(xs)*q)-1] if xs else None
def digest(raw):return hashlib.sha256(raw).hexdigest()
def emit(**fields):print(json.dumps(fields,separators=(',',':')),flush=True)
def csvout(path,rows):
    if not rows:return
    with path.open('x',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def call(binary,*args,at):
    p=subprocess.run([str(binary),*map(str,args)],cwd=at,capture_output=True,timeout=100,env=env)
    check(p.returncode==0,binary.name+' failed '+p.stderr.decode(errors='replace')[-550:])
    return p.stdout
def available():
    with ExitStack() as s:
        for ip in ips:
            for port in (26656,26657,26658,26659):
                h=s.enter_context(socket.socket())
                if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):h.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
                h.bind((ip,port))
class Request:
    def __init__(self,i=0):self.rpc=http.client.HTTPConnection(ips[i],26657,timeout=5)
    def fetch(self,method,params=None):
        data=json.dumps({'jsonrpc':'2.0','id':1,'method':method,'params':params or {}})
        self.rpc.request('POST','/',data,{'Content-Type':'application/json'})
        r=self.rpc.getresponse();d=json.loads(r.read())
        check(r.status==200 and 'result' in d,str(d.get('error',r.status))[:250])
        return d['result']
    def height(self):return int(self.fetch('status')['sync_info']['latest_block_height'])
    def close(self):self.rpc.close()

def fresh(home,n):
    available()
    call(B/'native.exe','--home','cli','testnet','--v','4','--n','0','--o','net','--populate-persistent-peers','--starting-ip-address',ips[0],at=home)
    call(B/'policytool.exe','keygen','--out-dir','p',at=home)
    for i,ip in enumerate(ips):
        cfg=home/'net'/f'node{i}/config/config.toml'
        text=cfg.read_text()
        for a,b in [('tcp://127.0.0.1:26658','tcp://'+ip+':26658'),('tcp://127.0.0.1:26657','tcp://'+ip+':26657'),
                    ('tcp://0.0.0.0:26656','tcp://'+ip+':26656'),('timeout_commit = "1s"','timeout_commit = "100ms"')]:
            check(a in text,'unexpected config, missing '+a)
            text=text.replace(a,b)
        text=text.replace('pex = true','pex = false').replace('upnp = true','upnp = false')
        check('tcp://0.0.0.0:' not in text and 'seeds = ""' in text and 'pex = false' in text,'local binding')
        cfg.write_text(text,encoding='utf8')
    genesis=json.loads((home/'net/node0/config/genesis.json').read_text())
    subjects=[e['address'] for e in genesis['validators']]
    targets=[subjects[0],subjects[0],subjects[0],subjects[1],subjects[2],subjects[3]]
    out=call(B/'control.exe','--dir','p','--mode','generate','--subjects',','.join(targets),'--n',n,at=home)
    registry=dict(Chain=genesis['chain_id'],Nodes=[dict(Address=v['address'],Power=v['power'],Host=ips[i]+':26659') for i,v in enumerate(genesis['validators'])])
    (home/'registry.json').write_text(json.dumps(registry))
    call(T/'keys.exe','registry.json','t',at=home)
    data=(home/'p/input.ndjson').read_bytes().splitlines()
    check(len(data)==n and len(set(data))==n,'non-unique input')
    return data,[int(x) for x in out.split()],subjects

def spawn(folder,args,children,stack,name,extra=None):
    log=stack.enter_context((folder/(name+'.log')).open('wb'))
    child=subprocess.Popen(list(map(str,args)),stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,
                           cwd=folder,env={**env,**(extra or {})},creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    children.append(child)
def boot(home,arm,folder,children,stack):
    available()
    shutil.copytree(home/'net',folder/'net')
    extra={}
    if arm=='T':
        shutil.copytree(home/'t',folder/'t')
        extra=dict(DOCKET_RULES=str(folder/'t/rules.json'))
    for i,ip in enumerate(ips):
        listen='tcp://'+ip+':26658'
        if arm=='P':args=[B/'control.exe','--listen',listen,'--dir',f'data{i}']
        else:args=[(T if arm=='T' else B)/'accuchain-app.exe','--listen',listen,'--state-dir',f'data{i}','--policy-config',home/'p/policy-public.json']
        spawn(folder,args,children,stack,f'app{i}',extra)
    time.sleep(.25)
    binary=T/'recovery.exe' if arm=='T' else B/('revised.exe' if arm=='D' else 'native.exe')
    for i in range(4):
        spawn(folder,[binary,'--home',f'net/node{i}','start','--log_level','error'],children,stack,f'node{i}',dict(extra,DOCKET_LOCAL=str(folder/'t'/str(i))) if arm=='T' else None)
    t=clock()
    while clock()-t<35:
        check(all(c.poll() is None for c in children),'local process ended')
        try:
            hs=[Request(i).height() for i in range(4)]
            if min(hs)>=6:return
        except (OSError,http.client.HTTPException):pass
        time.sleep(.1)
    raise RuntimeError('no common height six within 35 s')
def finish(children):
    for p in reversed(children):
        if p.poll() is None:p.terminate()
    for p in reversed(children):
        try:p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill();p.wait(timeout=5)

def measure(rep,arm,rate,seconds,inputs,subjects,out):
    seen={}; submitted={}; blocks={};summary=[]
    observer=Request()
    first=observer.height()
    dur=seconds; n=int(dur*rate)
    # One dedicated local observer. Its detection time includes up to a poll
    # interval plus query time. Clocks of validator processes are never mixed.
    token={x:i for i,x in enumerate(inputs[:n])}
    last=first
    def observe():
        nonlocal last
        while clock()<start+dur+15:
            upper=observer.height()
            for h in range(last+1,upper+1):
                res=observer.fetch('block',{'height':str(h)})
                t=clock()
                raw=res['block']['data']['txs'] or []
                txs=[base64.b64decode(x) for x in raw]
                m=0 if arm=='P' else 1
                if m:
                    check(len(txs)>0 and json.loads(txs[-1])['height']==h,'marker')
                ctrl=int(arm=='T')
                if ctrl:
                    proof=json.loads(txs[0])
                    check(proof['Base']['Height']==h and proof['Base']['Version']=='docket-timeout-v1','creation metadata')
                user=txs[ctrl:len(txs)-m]
                for tx in user:
                    k=token[tx]
                    check(k not in seen,'repeated work')
                    seen[k]=(h,t)
                blocks[h]={'h':h,'t_ms':round((t-start)*1000,3),'user':len(user),
                    'data_bytes':sum(map(len,txs)),'marker_bytes':len(txs[-1]) if m else 0,
                    'path_bytes':len(txs[0]) if ctrl else 0,'creation_round':len(proof['Path']) if ctrl else None,
                    'marker_root':json.loads(txs[-1])['app_hash'] if m else None,
                    'id':res['block_id']['hash'],'proposer':subjects.index(res['block']['header']['proposer_address'])}
                last=h
            if clock()>start+dur and len(seen)>=n:return
            time.sleep(.01)
    def offer(i):
        target=start+i/rate
        time.sleep(max(0,target-clock()))
        t=clock()
        resp=clients[i%4].fetch('broadcast_tx_sync',{'tx':base64.b64encode(inputs[i]).decode('ascii')})
        end=clock()
        submitted[i]=(t,end,int(resp['code']))
    clients=[Request() for i in range(4)]
    # Warm TCP connection, then use four fixed lanes at deterministic target times.
    for r in clients:r.height()
    lanes=[ThreadPoolExecutor(max_workers=1) for i in range(4)]
    start=clock()+.05
    with ThreadPoolExecutor(max_workers=1) as watch:
        f=watch.submit(observe)
        shots=[lanes[i%4].submit(offer,i) for i in range(n)]
        for x in shots:x.result()
        f.result()
    for pool in lanes:pool.shutdown()
    for r in clients:r.close()
    check(len(submitted)==n,'submission count')
    records=[]
    for i,(t,a,code) in sorted(submitted.items()):
        h,z=seen.get(i,(None,None))
        records.append(dict(index=i,tx_sha256=digest(inputs[i]),tx_bytes=len(inputs[i]),dispatch_ms=round((t-start)*1000,3),ack_ms=round((a-start)*1000,3),
                  code=code,observed_ms=round((z-start)*1000,3) if z else None,
                  height=h,latency_ms=round((z-t)*1000,3) if z else None))
    prefix=f'{rep}_{arm}_{rate}'
    csvout(out/(prefix+'_tx.csv'),records)
    check(len(blocks)>0,'no measured blocks')
    # Verify each inclusion and count wire-encoded block sizes after timing.
    for h in range(first+1,last+1,20):
        b=observer.fetch('blockchain',{'minHeight':str(h),'maxHeight':str(min(last,h+19))})
        for meta in b['block_metas']:
            number=int(meta['header']['height'])
            blocks[number]['block_bytes']=int(meta['block_size'])
            check(blocks[number]['id']==meta['block_id']['hash'],'block identity')
    for h,row in blocks.items():
        result=observer.fetch('block_results',{'height':str(h)})
        res=result.get('txs_results') or []
        check(len(res)==row['user']+int(arm!='P')+int(arm=='T') and all(int(x['code'])==0 for x in res),'final execution result')
        check(not result.get('validator_updates'),'voting update')
        row['executed_ok']=len(res)
        row['event_base64_bytes']=0
        ev=[x for x in (result['finalize_block_events'] or []) if x['type']=='accuchain.scheduler.v1']
        if arm!='P':
            check(len(ev)==1,'expected state event')
            val=ev[0]['attributes'][0]['value']
            row['event_base64_bytes']=len(val)
            snapshot=base64.b64decode(val)
            state=json.loads(snapshot)
            check(base64.b64decode(result['app_hash'])==hashlib.sha256(snapshot).digest() and
                  digest(snapshot).upper()==row['marker_root'] and state['height']==h,'hash chain')
            row['predicted_next']=subjects.index(state['proposer'])
            row['accepted_ids']=len(state['accepted_ids'])
            check(row['accepted_ids']==len(state['nullifiers']),'marker history size')
        row['app_hash']=result.get('app_hash')
        row['commit_round']=int(observer.fetch('commit',{'height':str(h)})['signed_header']['commit']['round'])
    eligible=[h for h in blocks if h>first+1 and blocks[h]['commit_round']==0 and arm!='P']
    matches=sum(blocks[h-1]['predicted_next']==blocks[h]['proposer'] for h in eligible)
    if arm in ('D','T'):check(matches==len(eligible),'round zero cache mismatch')
    csvout(out/(prefix+'_blocks.csv'),list(blocks.values()))
    deadline=clock()+15
    peers=[Request(i) for i in range(4)]
    while min(p.height() for p in peers)<last+1:
        check(clock()<deadline,'other nodes lagging')
        time.sleep(.05)
    basevals=None;witnesses=[]
    for i,p in enumerate(peers):
        tip=p.fetch('block',{'height':str(last)})['block_id']['hash']
        check(tip==blocks[last]['id'],'block disagreement')
        vals=[(x['address'],int(x['voting_power'])) for x in p.fetch('validators',{'height':str(last)})['validators']]
        vals.sort()
        check(len(vals)==4 and [v[0] for v in vals]==sorted(subjects) and len(set(x[1] for x in vals))==1,'voting profile')
        if basevals is None:basevals=vals
        check(vals==basevals,'voting weights')
        app=p.fetch('block_results',{'height':str(last)})['app_hash']
        check(app==blocks[last]['app_hash'],'app hash disagreement')
        witnesses.append(dict(peer=i,height=last,id=tip,root=app,members=vals))
        p.close()
    (out/(prefix+'_peers.json')).write_text(json.dumps(witnesses,separators=(',',':')),encoding='utf8')
    observer.close()
    obs=[r for r in blocks.values() if 0<r['t_ms']<=dur*1000]
    lag=[x['dispatch_ms']-1000*x['index']/rate for x in records]
    lats=[x['latency_ms'] for x in records if x['height']]
    in_window=sum(x['observed_ms'] is not None and x['observed_ms']<=dur*1000 for x in records)
    return dict(rep=rep,arm=arm,rate=rate,seconds=seconds,inputs_sha256=digest(b''.join(inputs[:n])),
           sent=n,check_ok=sum(x['code']==0 for x in records),observed=len(lats),by_deadline=in_window,
           rate_observed=in_window/dur,drain_limit_s=15,
           p50_ms=pct(lats,.50),p95_ms=pct(lats,.95),p99_ms=pct(lats,.99),
           dispatch_late_ms_max=round(max(lag),3) if lag else None,
           blocks=len(obs),blocks_s=len(obs)/dur,bytes_block_median=st.median(x['block_bytes'] for x in obs),
           later_rounds=sum(x['commit_round']!=0 for x in blocks.values()),path_bytes_median=st.median(x['path_bytes'] for x in obs),
           bytes_marker_median=st.median(x['marker_bytes'] for x in obs),
           last_event_b64=blocks[last]['event_base64_bytes'],common_tip=last,
           round0_comparisons=len(eligible),round0_matches=matches,tip_block_and_app_hash_agree=True,native_power=basevals[0][1])

def campaign(out,seconds,rates,runs,arms):
    for rep in range(1,runs+1):
        with tempfile.TemporaryDirectory(prefix='cmt_',dir=S) as tmp:
            home=Path(tmp).resolve()
            check('onedrive' not in str(home).lower(),'temporary path')
            data,costs,addresses=fresh(home,seconds*max(rates))
            emit(case='verification',rep=rep,ns_per_call=costs,input_bytes=list(set(map(len,data))))
            for index,rate in enumerate(rates):
                # Rotate order to distribute the first/last test effects across arms and rates.
                at=(rep-1+index)%len(arms)
                for arm in arms[at:]+arms[:at]:
                    children=[]
                    with tempfile.TemporaryDirectory(prefix='set_',dir=home) as case,ExitStack() as stack:
                        folder=Path(case)
                        try:
                            boot(home,arm,folder,children,stack)
                            row=measure(rep,arm,rate,seconds,data,addresses,out)
                            genhash={digest(f.read_bytes()) for f in (folder/'net').glob('node*/config/genesis.json')}
                            check(len(genhash)==1,'genesis differs')
                            row['genesis_sha256']=genhash.pop()
                            check(all(p.poll() is None for p in children),'child exited')
                            emit(case='network',**row)
                            with (out/'summary.ndjson').open('a',encoding='utf8') as f:
                                f.write(json.dumps(row,separators=(',',':'))+'\n')
                        except Exception:
                            finish(children)
                            for p in sorted(folder.glob('*0.log')):
                                print(p.name,p.read_text(errors='replace')[-700:],flush=True)
                            raise
                        finally:finish(children)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--bin',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--t-bin',type=Path,required=True)
    parser.add_argument('--pilot',action='store_true')
    args=parser.parse_args()
    B=args.bin.resolve();T=args.t_bin.resolve();S=T.parent/'trials';S.mkdir(exist_ok=True)
    env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
    env['GOMAXPROCS']='2'
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    plan={'arms':['P','A','D','T'],'repetitions':1 if args.pilot else 4,'seconds':3 if args.pilot else 8,
          'driver_sha256':digest(Path(__file__).read_bytes()),'rates':[8] if args.pilot else [0,8,32,64],'binary_hashes':{},
          'protocol':'rotation (repetition-1 + rate index) modulo four, fresh directories'}
    for path,files in [(B,['native','revised','control','policytool','accuchain-app']),(T,['recovery','keys','accuchain-app'])]:
        for k in files:plan['binary_hashes'][('T/' if path==T else 'legacy/')+k]=digest((path/(k+'.exe')).read_bytes())
    (out/'plan.json').write_text(json.dumps(plan,indent=2))
    campaign(out,plan['seconds'],plan['rates'],plan['repetitions'],plan['arms'])
