"""Timed local CometBFT comparison. Use the frozen executables; changing
the external sender, rate or arm order never recompiles a validator.
No remote endpoints, published test keys, or user accounts are needed.
"""
from pathlib import Path
import sys, os, json, base64, gzip, hashlib, subprocess, tempfile
import argparse, shutil, time, platform, datetime,traceback
from contextlib import ExitStack
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/'recovery3'))
import compare as old
from compare import check, digest, Request
from evaluate import run_metrics
arms='PADT'
schedules={'pilot':([0,64,1024,2048],5,1),'main':([0,8,32,64,128,256,512,1024,2048],8,8),
           'long':([64,256,512],24,4),'extra':([1024,2048,4096],8,4)}
# Test fixture construction writes each artifact before the timed study.
# Raise only the external tool deadline. The versioned builder and every
# executable remain byte-for-byte identical to the frozen setup.
def setup_command(binary,*args,at):
    p=subprocess.run([str(binary),*map(str,args)],cwd=at,capture_output=True,
        timeout=2400 if '--mode' in args and 'generate' in args else 100,env=old.env)
    check(p.returncode==0,binary.name+' failed '+p.stderr.decode(errors='replace')[-350:])
    return p.stdout
old.call=setup_command
def enc(o):return json.dumps(o,separators=(',',':'),ensure_ascii=True,allow_nan=False).encode()
def b64(b):return base64.b64decode(b,validate=True)
def read(f):return json.loads(f.read_bytes())
def sha(f):return digest(f.read_bytes())
def packed(f,x):
    data=enc(x)
    check(not any(s in data for s in (b'private_key',b'PRIVATE KEY',b'priv_key',b'control_token',b'file://',b'USERPROFILE',b'Users\\\\')),'unexpected field in public evidence')
    with f.open('xb') as z:z.write(gzip.compress(data,compresslevel=5,mtime=0))
    return sha(f)
def log(f,x):
    with f.open('ab',buffering=0) as d:d.write(enc(x)+b'\n')
def design(which):
    rates,sec,t=schedules[which];s=[]
    for rep in range(1,t+1):
        # Counterbalance rate positions and predecessor arms. For each rate
        # one block of four runs puts each arm in each position once.
        pos=(rep-1)//2
        order=rates[pos:]+rates[:pos]
        if rep%2==0:order=order[::-1]
        for rate in order:
            rotation=(rep-1+rates.index(rate))%4
            labels=[arms[(j+rotation)%4] for j in (0,1,3,2)]
            for arm in labels:s.append([rep,rate,arm,sec])
    return s
def comfiles(b,t):
    return {k:sha((t if k.startswith('T/') else b)/(k.split('/')[1]+'.exe'))
        for k in ('P/native','D/revised','P/control','D/accuchain-app','P/policytool','T/recovery','T/keys','T/accuchain-app')}
def plan(which,b,t,sender):
    return dict(design=which,order=design(which),binary=comfiles(b,t),sender=sha(sender),
            inputs={str(k):sha(f)for k,f in [('benchmark',Path(__file__)),('sender',here/'sender.go'),('base',Path(old.__file__))]},
            os=platform.system(),release=platform.release(),version=platform.version(),logical_cpus=os.cpu_count(),goproc=2,
            lanes=32,poll_sleep_ms=10,drain=25,commit_ms=100,warm_height=6,
            clock='monotonic observer and sender in a single process, microseconds')
def observed(row,arm,data,genesis,folder):
    # All expensive checks run AFTER the observation window, also for overload.
    clients=[Request(i)for i in range(4)]
    for c in clients:c.rpc.timeout=30
    observer=clients[0];blocks=row['Blocks']or []
    try:
        check(blocks and row['First']>=6,'no block measured')
        ids={v['address']for v in genesis['validators']}
        positions={z['Height']:z for z in blocks}
        first,last=blocks[0]['Height'],blocks[-1]['Height']
        check(list(positions)==list(range(row['First']+1,last+1)),'non-contiguous observations')
        # Status can expose a stored block before FinalizeBlock has persisted its
        # result. Collection is outside the sender's observation clock. Require
        # a successor on all peers BEFORE asking for any application results.
        deadline=time.monotonic()+120
        while min(c.height() for c in clients)<last+1:
            check(time.monotonic()<deadline,'post-window missing successor');time.sleep(.1)
        for a in range(first,last+1,20):
            packet=observer.fetch('blockchain',{'minHeight':str(a),'maxHeight':str(min(last,a+19))})
            for part in packet['block_metas']:
                z=positions[int(part['header']['height'])]
                check(z['Hash']==part['block_id']['hash'],'block hash mismatch')
                z['Bytes']=int(part['block_size'])
        prior=observer.fetch('block',{'height':str(first-1)})
        initial=observer.fetch('block_results',{'height':str(first-1)})
        row['Predecessor']=prior['block_id']
        row['PreApp']=initial['app_hash']
        row['Initial']=next((v['attributes'][0]['value']for v in initial.get('finalize_block_events')or []if v['type']=='accuchain.scheduler.v1'),None)
        check((row['Initial']is None)==(arm=='P'),'initial application evidence')
        parent=prior['block_id'];running_app=initial['app_hash']
        state_count=0
        for z in blocks:
            h=z['Height'];args={'height':str(h)}
            ctrl=[z['Path']]if arm=='T'else []
            suffix=[z['Marker']] if arm!='P'else []
            raw=observer.fetch('block',args)
            check(raw['block_id']['hash']==z['Hash'] and z['Author']in ids and
                  z['Author']==raw['block']['header']['proposer_address'],'proposer')
            header=raw['block']['header']
            check(header['last_block_id']==parent and header['app_hash']==b64(running_app).hex().upper(),'header binding')
            z['Parts']=raw['block_id']['parts'];parent=raw['block_id']
            original=[b64(y)for y in raw['block']['data']['txs']or []]
            check(original==[b64(s)for s in ctrl]+[data[j]for j in z['Users']]+[b64(s)for s in suffix],'full input bytes')
            raw['block']['data']['txs']=[]
            z['Wire']=raw['block']
            result=observer.fetch('block_results',args)
            res=result.get('txs_results')or []
            check(len(res)==len(original)and all(int(x['code'])==0 for x in res)and not result.get('validator_updates'),'bad execution or validator update')
            z.update(Executed=len(res),Payload=sum(map(len,original)),App=result['app_hash'])
            running_app=z['App']
            events=[e for e in (result['finalize_block_events']or []) if e['type']=='accuchain.scheduler.v1']
            check(len(events)==int(arm!='P'),'wrong event count')
            z['Event']=0
            if events:
                s=events[0]['attributes'][0]['value'];buf=b64(s);view=json.loads(buf)
                state_count+=len(z['Users'])
                check(len(view['accepted_ids'])==len(view['nullifiers'])==state_count,'history length')
                marker=json.loads(b64(z['Marker']))
                check(marker['height']==view['height']==h and marker['app_hash']==digest(buf).upper()==b64(z['App']).hex().upper(),'digest binding')
                z.update(Next=view['proposer'],Accepted=state_count,Event=len(s))
            commit=observer.fetch('commit',args)['signed_header']['commit']
            check(commit['block_id']['hash']==z['Hash'] and int(commit['height'])==h,'commit identity')
            z['Round']=int(commit['round'])
            z['Signatures']=commit['signatures']
        records=[]
        for i,p in enumerate(clients):
            args={'height':str(last)}
            block=p.fetch('block',args)['block_id']['hash']
            vv=p.fetch('validators',args)['validators']
            voters=sorted([[v['address'],int(v['voting_power'])]for v in vv])
            root=p.fetch('block_results',args)['app_hash']
            header=p.fetch('block',{'height':str(last+1)})['block']['header']['app_hash']
            check(block==blocks[-1]['Hash'] and root==blocks[-1]['App']and b64(root).hex().upper()==header,'tip verification')
            check(voters==sorted([[v,1]for v in ids]),'voting weights')
            records.append([i,last,block,root,header,voters])
        row['Peers']=records
    finally:
        for p in clients:p.close()
def trial(home,arm,rate,dur,sender,inputs,g):
    processes=[]
    with tempfile.TemporaryDirectory(prefix='trial-',dir=home) as wd,ExitStack()as stack:
        folder=Path(wd)
        try:
            old.boot(home,arm,folder,processes,stack)
            output=folder/'raw.json'
            done=subprocess.run([sender,home/'p/input.ndjson',arm,str(rate),str(dur),output],cwd=folder,
              capture_output=True,env=old.env,timeout=dur+75,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            check(done.returncode==0,'sender '+done.stderr.decode(errors='replace').split('goroutine')[0][:130])
            row=read(output)
            try:
                observed(row,arm,inputs,g,folder)
            except Exception:
                print('diagnostic',arm,'first',row['First'],'observer',row['Blocks'][-1]['Height'] if row['Blocks']else None,'processes',[c.poll()for c in processes],flush=True)
                for f in folder.glob('*.log'):
                    if f.stat().st_size:
                        data=f.read_bytes()[-640:]
                        print(f.name,data.decode('utf8','replace')[-285:],flush=True)
                raise
            check(all(c.poll()is None for c in processes),'child exited')
            return row
        finally:old.finish(processes)

def main(a):
    old.B=b=a.base.resolve()/'bin';old.T=t=a.test.resolve()/'bin'
    old.env={k:v for k,v in os.environ.items() if k.upper()in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
    old.env['GOMAXPROCS']='2'
    scratch=t.parent/'trials';scratch.mkdir(exist_ok=True)
    sender=a.sender.resolve()
    declaration=plan(a.which,b,t,sender)
    manifest=read(a.freeze)
    check(all(sha(t/k)==v for k,v in manifest['build']['binaries'].items()),'changed T binary')
    check(all(sha(b/k)==v for k,v in manifest['comparators'].items()),'changed comparison binary')
    check(sha(Path(old.__file__))==manifest['files']['compare.py'],'wrong setup script')
    check(manifest['build']==read(t.parent/'manifest.json'),'not frozen T')
    out=a.output.resolve();out.mkdir(exist_ok=False,parents=True)
    (out/'plan.json').write_bytes(enc(declaration)+b'\n')
    fails=0
    for rep in sorted(set(z[0] for z in declaration['order'])):
        group=[r for r in declaration['order']if r[0]==rep]
        with tempfile.TemporaryDirectory(dir=scratch,prefix='grp')as d:
            home=Path(d)
            inputs,verification,subjects=old.fresh(home,max(j[1]*j[3] for j in group))
            gs=[(home/f'net/node{i}/config/genesis.json').read_bytes() for i in range(4)]
            check(len(set(gs))==1,'different genesis at peers')
            g=json.loads(gs[0])
            x=dict(genesis=base64.b64encode(gs[0]).decode(),inputs=[base64.b64encode(v).decode()for v in inputs],
                   policy=read(home/'p/policy-public.json'),rules=read(home/'t/rules.json'))
            fixture=packed(out/f'input-{rep}.json.gz',x)
            for j,rate,arm,dur in group:
                f0=f'{rep}-{rate}-{arm}.json.gz'
                entry=dict(rep=rep,rate=rate,arm=arm,seconds=dur,fixture=fixture,file=f0)
                try:
                    check(comfiles(b,t)==declaration['binary']and sha(sender)==declaration['sender'],'different executables')
                    row=trial(home,arm,rate,dur,sender,inputs,g)
                    entry.update(sha256=packed(out/f0,row))
                    stats=run_metrics(row,inputs,g,rate,dur,arm)
                    entry.update(status='ok',stats=stats)
                    print(rep,rate,arm,stats['sent'],stats['ok'],stats['by'],stats['observed'],stats['p99_ms'],flush=True)
                except Exception as e:
                    fails+=1
                    entry.update(status='failed',reason=type(e).__name__)
                    print('FAILED',rep,rate,arm,type(e).__name__,str(e)[:190],flush=True)
                    traceback.print_exc(limit=5)
                log(out/'runs.ndjson',entry)
                if fails>=3 or (a.which=='pilot' and fails):raise RuntimeError('halt to inspect')
    check(declaration==plan(a.which,b,t,sender),'inputs changed during campaign')
    if fails:raise SystemExit(1)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('which',choices=schedules)
    for k in ['base','test','sender','freeze','output']:p.add_argument(k,type=Path)
    main(p.parse_args())
