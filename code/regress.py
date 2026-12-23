"""Run from the project root on Windows. Requires Python 3.10+, Node.js and
the original release zip and manifest. The program writes only to a fresh
temporary directory outside this project and prints the results to stdout.
All file handles and process controls are limited to the local test replicas.
"""
from pathlib import Path
import hashlib, json, os, tempfile, time, zipfile, subprocess, shutil, socket, sys
from collections import Counter
from contextlib import ExitStack

# This reproduction uses only a fixed, reviewed package in the local workspace.
ROOT=Path.cwd()
COPY=ROOT/'00_重投工作区'/'Docket_重投修订'/'code'/'experiments'
if not COPY.exists() and Path(__file__).is_file(): COPY=Path(__file__).resolve().parent/'experiments'
import math,statistics,threading,platform
def report(label,**data):
    print(json.dumps({'case':label,**data},separators=(',',':')),flush=True)

PKG=ROOT/'xuzhe-TDSC_260810_[expri]'/'release/reproducibility/Docket_Reproducibility_Package.zip'
EXPECTED='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f'
def must(ok,msg):
    if not ok: raise RuntimeError(msg)
def sha(b):
    return hashlib.sha256(b).hexdigest()
must(sha(PKG.read_bytes())==EXPECTED,'Unexpected release archive')
manifest=dict()
for line in (PKG.parents[2]/'experiments/manifests/REPRODUCIBILITY_MANIFEST.sha256').read_text(encoding='utf-8-sig').splitlines():
    if line.strip():
        f,n=line.split(maxsplit=1)
        manifest[n]=f
files=['code/bft_prototype/replica.mjs','code/bft_prototype/network_crypto.mjs',
       'code/common/canonical_json.mjs','code/reference_model/reference_model.mjs',
       'runners/control_auth.mjs','runners/run_censorship_network.mjs',
       'runners/run_restart_smoke.mjs','runners/run_network_smoke.mjs']
def entry(path):
    name='experiments/'+path
    with zipfile.ZipFile(PKG) as z:
        raw=z.read(name)
    must(sha(raw)==manifest[name],name+' hash mismatch')
    return raw
rc='runs/rc7/'
base=rc+'censorship-network-01/'
ids=['v1','v2','v3','v4']
def j(path):
    return json.loads(entry(path))
def records(b):
    return [json.loads(x) for x in b.splitlines() if x]
def commits(b):
    return [e for e in records(b) if e['type']=='COMMITTED']
def seqkey(e):
    return tuple(e[k] for k in ['height','round','proposer','proposal_digest','state_root'])
orig=j(base+'result.json')
initial=[entry(base+'run/'+i+'/events.ndjson') for i in ids]
truth=[seqkey(r) for r in commits(initial[0])]
must(len(truth)==2000 and all([seqkey(r) for r in commits(log)]==truth for log in initial),'historical sequence')
node=shutil.which('node.exe') or shutil.which('node')
env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
def extract(work,fixed=True):
    ex=work/'experiments'
    names=files+['runners/run_network_extended.mjs']
    if fixed:names+=['code/bft_prototype/checkpoint.mjs']
    for path in names:
        f=ex/path
        f.parent.mkdir(parents=True,exist_ok=True)
        with f.open('xb') as stream:stream.write((COPY/path).read_bytes() if fixed else entry(path))
    return ex
def ports_free(*bases):
    with ExitStack() as stack:
        for b in bases:
            for p in range(b,b+4):
                s=stack.enter_context(socket.socket())
                s.bind(('127.0.0.1',p))
def run(work,cmd,limit=120):
    proc=subprocess.run([node,*cmd],cwd=work,env=env,capture_output=True,text=True,encoding='utf-8',errors='replace',timeout=limit)
    if proc.returncode:
        raise RuntimeError('Local test failed: '+proc.stderr[-1450:])
    return proc.stdout
def tempdir():
    target=Path(os.environ['TEMP']).resolve()
    must('onedrive' not in str(target).lower() and not target.is_relative_to(ROOT),'outside synced project')
    tmp=tempfile.TemporaryDirectory(prefix='dkr_',dir=target)
    verified=Path(tmp.name).resolve()
    must(verified.parent==target and verified.name.startswith('dkr_'),'unexpected scratch path')
    return tmp

def checkpoint(work):
    ex=extract(work)
    # Only the copy of the driver is changed. Preserve the original validity height,
    # four signed test items and target configuration. Let automatic stepping end at 1189.
    script=(ex/files[5]).read_text(encoding='utf-8')
    must(script.count('auto_drive_until_height: TARGET_HEIGHT.toString()')==1,'stop marker')
    must(script.count('const finalStatuses = await waitFor')==1,'driver marker')
    part=script.split('const finalStatuses = await waitFor')[0]
    part=part.replace('auto_drive_until_height: TARGET_HEIGHT.toString()','auto_drive_until_height: "1189"')
    part+="""
    await waitFor(async () => {
      const all=await statuses();
      return all.every(s => s.height==="1189") ? all : false;
    },120000,"checkpoint 1189");
} finally {
    await stopAll();
}
"""
    (ex/'runners/checkpoint.mjs').write_text(part,encoding='utf-8')
    ports_free(19241)
    run(work,['experiments/runners/checkpoint.mjs'],145)
    runpath=ex/base/'run'
    for i in ids:
        e=(runpath/i/'events.ndjson').read_bytes()
        must([seqkey(q) for q in commits(e)]==truth[:1189],i+' historical prefix')
        must(b'EPERM' not in e,'unexpected exception while preparing')
    report("checkpoint",commits_matched=4*1189)
    return runpath

import http.client, secrets, ctypes
from ctypes import wintypes
from contextlib import contextmanager

@contextmanager
def reader(file,mode):
    # A read-only handle in the isolated working copy, scoped to this step.
    if mode=='none':
        yield
        return
    api=ctypes.WinDLL('kernel32',use_last_error=True)
    op=api.CreateFileW
    op.restype=wintypes.HANDLE
    op.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,
                 wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    close=api.CloseHandle
    close.argtypes=[wintypes.HANDLE]
    close.restype=wintypes.BOOL
    share={'allow':7,'deny':3}[mode]  # share read and write, with or without share-delete
    handle=op(str(file),0x80000000,share,None,3,128,None)
    if handle==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    try:yield
    finally:close(handle)

class Local:
    def __init__(self,work,rd,port=19241):
        self.port=port
        self.work=work
        self.rd=rd
        self.token=secrets.token_urlsafe(32)
        self.children=[]
    def call(self,i,op,expected=200):
        post=op!='status'
        h=http.client.HTTPConnection('127.0.0.1',self.port+i,timeout=3)
        try:
            h.request('POST' if post else 'GET','/control/'+op if post else '/status',
                      b'{}' if post else None,{'Authorization':'Bearer '+self.token,
                      'Connection':'close','Content-Type':'application/json'})
            resp=h.getresponse()
            ans=json.loads(resp.read())
            must(resp.status==expected,op+' unexpected response '+str(resp.status))
            return ans
        finally:h.close()
    def status(self,expected=None):
        until=time.monotonic()+90
        while time.monotonic()<until:
            if any(c.poll() is not None for c in self.children):
                raise RuntimeError("local replica exited early")
            try:
                rows=[self.call(i,'status') for i in range(4)]
                if expected is None or [int(r['height']) for r in rows]==expected:
                    return rows
            except OSError:pass
            time.sleep(.02)
        raise RuntimeError("timeout waiting for local heights "+str(expected))
    def start(self):
        ports_free(self.port)
        for name in ids:
            cmd=[node,'experiments/code/bft_prototype/replica.mjs','--config',str(self.rd/(name+'.config.json'))]
            c=subprocess.Popen(cmd,cwd=self.work,env={**env,'ACCUCHAIN_CONTROL_TOKEN':self.token},
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
            self.children.append(c)
        return self.status()
    def stop(self):
        for i,c in enumerate(self.children):
            if c.poll() is None:
                try:self.call(i,'stop')
                except Exception:pass
        for c in self.children:
            try:c.wait(timeout=5)
            except subprocess.TimeoutExpired:
                c.terminate()
                c.wait(timeout=5)
                raise RuntimeError('test instance did not stop normally')
        errors=[]
        for index,c in enumerate(self.children):
            detail=c.stderr.read().decode('utf-8','replace')
            c.stderr.close()
            if c.returncode!=0: errors.append((ids[index],c.returncode,detail[-1400:]))
        self.children=[]
        must(not errors,'exit failure '+repr(errors))
    def restart_first(self):
        c=self.children[0]
        self.call(0,'stop')
        must(c.wait(timeout=8)==0,'v1 stop failed')
        c.stderr.close()
        ports_free_first=socket.socket()
        try:ports_free_first.bind(('127.0.0.1',self.port))
        finally:ports_free_first.close()
        self.children[0]=subprocess.Popen(c.args,cwd=self.work,env={**env,'ACCUCHAIN_CONTROL_TOKEN':self.token},
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        return self.status()
    def step(self,h):
        proposer=truth[h-1][2]
        self.call(ids.index(proposer),'drive')
        return self.status([h]*4)

def verify(rows,heights):
    for n,r,h in zip(ids,rows,heights):
        must(r['identity_id']==n and int(r['height'])==h and r['state_root']==truth[h-1][-1],n+' restart root')
        must(r['authorization_hash']==orig['authorization_hash'] and r['current_proposer']==truth[h][2],
             n+' authorization and next proposer')
        must(r['consumed_nullifiers']==4 and r['work_balances']['v1']=='64'
             and r['scheduler_weights']['v1']=='65',n+' credit')
def disk(rd):
    return [(rd/i/'state.json').read_bytes() for i in ids]
def states(blobs):
    return [int(json.loads(b)['height']) for b in blobs]

def dump(work):
    for p in work.rglob('stderr.log'):
        data=p.read_text(encoding='utf-8',errors='replace')
        if data:print(p.name, data[-700:],file=sys.stderr,flush=True)

def smoke(work):
    ex=extract(work)
    ports_free(19101,19211)
    for name,args in [('network_smoke',[]),('restart_smoke',[]),('network_extended',['--mode','all-withholding'])]:
        run(work,['experiments/runners/run_'+name+'.mjs',*args],60)
    restart=json.loads((ex/rc/'restart-smoke-01/RESULT.json').read_text())
    before=json.loads((ex/rc/'network-smoke-01/RESULT.json').read_text())
    must(restart['status']=='PASS' and restart['recovered_state_root']==before['height_2_state_root'] and
         restart['authorization_hash']==before['authorization_hash'] and restart['post_restart_committed_height']==3,'smoke 2 to 3')
    report('smoke',recovered_height=restart['recovered_height'],post_restart_height=restart['post_restart_committed_height'],
           next_proposer=restart['agreed_next_proposer_after_restart'],root_match=True,auth_match=True,all_withholding=True)

def qtile(data,q):
    return sorted(data)[math.ceil(len(data)*q)-1]

def check_clean(work,fixed=True,pair=0):
    ex=extract(work,fixed)
    ports_free(19241)
    run(work,['experiments/runners/run_censorship_network.mjs'],300)
    rd=ex/base/'run'
    raw=json.loads((ex/base/'result.json').read_text())
    must(raw['status']=='PASS','failed clean run')
    fields=['proposer_counts','observed_share','scheduler_weight_v1','work_balance_v1','longest_attacker_run_heights',
         'inclusion_delay_heights','authorization_hash','state_root','committed_heights','steady_state_window']
    for key in fields:must(raw[key]==orig[key],'unexpected '+key)
    metrics=[]
    for name in ids:
        media=rd/name
        rows=records((media/'events.ndjson').read_bytes())
        ev=[r for r in rows if r['type']=='COMMITTED']
        must([seqkey(x) for x in ev]==truth,'proposal/state sequence')
        if fixed:
            pairs=[(x['height'],x['state_root']) for x in rows if x['type']=='PERSIST_OK' and x['height']!='0']
            must(pairs==[(v[0],v[-1]) for v in truth],'readback mismatch')
            must([x['type'] for x in rows if x['type'] in ('DECIDED','PERSIST_OK','COMMITTED') and x.get('height')!='0']==
                 ['DECIDED','PERSIST_OK','COMMITTED']*2000,'persistence event order')
        must(not any(x['type']=='PERSIST_FAILED' for x in rows),'persistence failed')
        must((media/'state.json').read_bytes()==entry(base+'run/'+name+'/state.json'),'final image')
        met=json.loads((media/'metrics.json').read_bytes())
        intervals=[b['ts_ms']-a['ts_ms'] for a,b in zip(ev,ev[1:])]
        must(len(intervals)==1999 and met['commits']==2000,'measurement length')
        metrics.append(dict(id=name,intercommit_ms=[qtile(intervals,q) for q in (.5,.95,.99)],
            rename_errors=sum('rename' in e.get('error','') for e in rows),
            retries=sum(e['type']=='RENAME_RETRY' for e in rows),
            journal_bytes=(media/'decisions.ndjson').stat().st_size if fixed else 0,
            events_bytes=(media/'events.ndjson').stat().st_size))
    report('network',pair=pair,revision=fixed,elapsed_ms=raw['elapsed_ms'],matching_records=8000,
           matching_terminal_files=4,readbacks=8000 if fixed else None,replicas=metrics,
           **{k:raw[k] for k in fields})
    if fixed and pair==0:
        net=Local(work,rd); tick=time.monotonic()
        try:
            result=net.start()
            must(all(r['ready'] and r['state_root']==orig['state_root'] and r['authorization_hash']==orig['authorization_hash']
                     and r['height']==r['persisted_height']==r['journal_height']=='2000' for r in result),'terminal restart')
            must(len({r['current_proposer'] for r in result})==1,'next proposer')
            report('terminal_restart',restored=2000,next_proposer=result[0]['current_proposer'],
                   startup_s=round(time.monotonic()-tick,3),matching_files=len(set(disk(rd)))==1)
        finally:net.stop()

def wait_state(net,blocked):
    deadline=time.monotonic()+12
    while time.monotonic()<deadline:
        r=net.status()
        if all(x.get('height')=='1190' for x in r[1:]) and (
             (blocked and r[0].get('ready') is False) or (not blocked and r[0].get('height')=='1190')):
            return r
        time.sleep(.01)
    raise RuntimeError('unexpected response after replacement')

def fault_cases(work,count=3):
    rd=checkpoint(work)
    v1=rd/'v1'
    backup={(rd/i/f):(rd/i/f).read_bytes() for i in ids for f in ('state.json','events.ndjson','decisions.ndjson','metrics.json')}
    expect={}
    for rep in range(1,count+1):
        for mode,who in [('none','all'),('other','all'),('allow','all'),('deny','all'),
                         ('deny','v1'),('transient','all'),('transient','v1')]:
            for p,b in backup.items():p.write_bytes(b)
            must(not any((rd/i/'state.json.tmp').exists() for i in ids),'leaked tmp')
            net=Local(work,rd)
            blocked=mode in ('allow','deny')
            try:
                verify(net.start(),[1189]*4)
                start=(v1/'events.ndjson').stat().st_size
                held=v1/('metrics.json' if mode=='other' else 'state.json')
                def lines():
                    with (v1/'events.ndjson').open('rb') as f:
                        f.seek(start);return f.read()
                if mode=='transient':
                    # Release after the first retry is visible, while the bounded retry is active.
                    with reader(held,'deny'):
                        hit=threading.Event()
                        def monitor():
                            for k in range(400):
                                if b'RENAME_RETRY' in lines():hit.set();return
                                time.sleep(.001)
                        from concurrent.futures import ThreadPoolExecutor
                        pool=ThreadPoolExecutor(2)
                        watcher=pool.submit(monitor)
                        drive=pool.submit(net.call,0,'drive')
                        hit.wait(1)
                    pool.shutdown()
                    drive.result();watcher.result()
                    must(hit.is_set(),'temporary hold not observed')
                    status=wait_state(net,False)
                else:
                    with reader(held,'allow' if mode=='other' else mode):
                        net.call(0,'drive')
                        status=wait_state(net,blocked)
                events=records(lines())
                tries=[e for e in events if e['type']=='RENAME_RETRY']
                saved=disk(rd)
                if not expect:expect[1190]=saved[1]
                must(saved[1:]==[expect[1190]]*3,'peer image mismatch')
                if blocked:
                    must(status[0]['recovery_required'] and status[0]['journal_height']=='1190' and
                         status[0]['persisted_height']=='1189' and status[0]['storage_error']['code']=='EPERM','fail-stop')
                    must(len(tries)==4 and sum(e['type']=='PERSIST_FAILED' for e in events)==1 and
                         not any(e['type']=='COMMITTED' for e in events),'unavailable state reported as committed')
                    must(saved[0]==backup[v1/'state.json'] and (v1/'state.json.tmp').read_bytes()==expect[1190],'bad pending image')
                    must(net.call(0,'drive',503)['ready'] is False,'quarantined drive')
                else:
                    verify(status,[1190]*4)
                    must((mode=='transient')==bool(tries),'retry control')
                    must(saved[0]==expect[1190] and not (v1/'state.json.tmp').exists(),'normal materialization')
                start_tick=time.monotonic()
                if who=='all':
                    net.stop()
                    restored=net.start()
                else:
                    restored=net.restart_first()
                duration=time.monotonic()-start_tick
                verify(restored,[1190]*4)
                must(all(r['ready'] and r['height']==r['persisted_height']==r['journal_height'] for r in restored),'ready height')
                must(disk(rd)==[expect[1190]]*4 and not (v1/'state.json.tmp').exists(),'restart files')
                observations=records(lines())
                visible=[e for e in observations if e['type']=='COMMITTED']
                must(len(visible)==1 and seqkey(visible[0])==truth[1189] and
                     bool(visible[0].get('recovered'))==blocked,'duplicate or missing observation')
                if blocked:
                    must(any(e['type']=='REPLAY_INSTALLED' and e['height']=='1190' for e in records(lines())),'missing verified recovery')
                verify(net.step(1191),[1191]*4)
                if 1191 not in expect:expect[1191]=disk(rd)[0]
                must(disk(rd)==[expect[1191]]*4,'next step mismatch')
                report('restart',repeat=rep,handle=mode,restart=who,retries=len(tries),error_code='EPERM' if blocked else None,
                       v1_pre_restart=states(saved)[0],readiness_before_restart=status[0]['ready'],
                       replayed=blocked,unique_observation=True,blocked_drive=blocked,recovered=1190,identical_files=4,
                       restart_to_ready_s=round(duration,3),next_proposer='v4',post_restart=1191,authorization_match=True)
            finally:
                time.sleep(.3)
                net.stop()


def longrun(work):
    # The historical long run used randomly generated test keys. For this A/B pair
    # give both programs exactly the same deterministic developer identities.
    ref=None;images=None
    for fixed in (False,True):
        folder=work/('after' if fixed else 'before')
        ex=extract(folder,fixed)
        ext=(ex/'runners/run_network_extended.mjs').read_text(encoding='utf8')
        fixture=(ex/'runners/run_censorship_network.mjs').read_text(encoding='utf8')
        block=fixture[fixture.index('function identity('):fixture.index('if (!Number.isInteger(ADMISSIONS)')]
        ext=ext.replace('.map(generateSigningIdentity);','.map(identity);').replace('generateSigningIdentity("policy-main")','identity("policy-main")')
        must(ext.count('generateSigningIdentity')==1,'test identity placement')
        (ex/'runners/longrun_pair.mjs').write_text(block+'\n'+ext,encoding='utf8')
        ports_free(19201)
        run(folder,['experiments/runners/longrun_pair.mjs','--mode','longrun'],1200)
        d=ex/rc/'network-longrun-01'
        r=json.loads((d/'RESULT.json').read_text())
        must(r['status']=='PASS' and r['committed_heights_all_replicas']=='10000' and
             r['work_balance_v1']=='8' and r['consumed_nullifiers']==1,'long run outcome')
        if ref is None:
            ref=[seqkey(e) for e in commits((d/'run/v1/events.ndjson').read_bytes())]
            images=disk(d/'run')
        must(len(ref)==10000 and len(set(images))==1 and disk(d/'run')==images,'longrun images')
        retries=0;rename_errors=0;bytes_used=[]
        for name in ids:
            media=d/'run'/name
            rows=records((media/'events.ndjson').read_bytes())
            must([seqkey(e) for e in rows if e['type']=='COMMITTED']==ref,'longrun diff')
            retries+=sum(e['type']=='RENAME_RETRY' for e in rows)
            rename_errors+=sum('rename' in e.get('error','') for e in rows)
            if fixed:
                pairs=[(e['height'],e['state_root']) for e in rows if e['type']=='PERSIST_OK' and e['height']!='0']
                must(pairs==[(x[0],x[-1]) for x in ref],'readback verification')
                bytes_used.append((media/'decisions.ndjson').stat().st_size)
        report('longrun',revision=fixed,bytes=bytes_used,elapsed_ms=r['elapsed_ms'],retries=retries,rename_errors=rename_errors,
               records_checked=40000,terminal_hash=sha(images[0]),state_root=ref[-1][-1],activation_proposer=ref[0][2],
               weights=json.loads(images[0])['omega']['scheduler_weights'],allocation=Counter(row[2] for row in ref[1:]),
               trace_hash=sha(json.dumps(ref,separators=(',',':')).encode()))
        if fixed:
            net=Local(folder,d/'run',19201)
            try:
                restored=net.start()
                must(all(e['ready'] and e['height']==e['journal_height']==e['persisted_height']=='10000'
                         and e['state_root']==r['final_state_root'] and e['authorization_hash']==r['authorization_hash']
                         and e['current_proposer']==r['agreed_next_proposer'] for e in restored),'10k recovery')
                report('long_restart',height=10000,all_restored=True,next_proposer=restored[0]['current_proposer'])
            finally:net.stop()

def storage_checks(work):
    # Reuse fresh testnet files only. Check failure paths before binding a port.
    ex=extract(work)
    ports_free(19101)
    run(work,['experiments/runners/run_network_smoke.mjs'])
    rd=ex/rc/'network-smoke-01'/'run'; d=rd/'v1'
    before={p:p.read_bytes() for p in (d/'events.ndjson',d/'decisions.ndjson',d/'state.json')}
    header,one,two=before[d/'decisions.ndjson'].splitlines(keepends=True)
    events=before[d/'events.ndjson']
    gen=(rd/'v1.config.json')
    helper="""import { CheckpointStore } from './experiments/code/bft_prototype/checkpoint.mjs';
import fs from 'node:fs';
const config = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const log=[];
const db=new CheckpointStore(config.data_dir,config.identity_id,config.genesis_state,
  (t,r)=>log.push({event:t,height:r.height}));
try {
  const s=db.recover();
  console.log(JSON.stringify({ready:true,height:s.height,events:log}));
} catch(e){console.log(JSON.stringify({ready:false,error:e.name}));}
"""
    (work/'load.mjs').write_text(helper,encoding='utf8')
    def restore():
        for f,b in before.items():f.write_bytes(b)
    def attempt(label,result):
        data=json.loads(run(work,['load.mjs',str(gen)]))
        must(data['ready']==result,label+' readiness')
        if result:must((d/'state.json').read_bytes()==before[d/'state.json'] and data['height']=='2',label)
        report('storage_control',check=label,ready=result,terminal_exact=result)
        return data
    restore();attempt('clean',True)
    (d/'state.json').unlink();attempt('missing_image',True)
    restore()
    (d/'decisions.ndjson').write_bytes(header+one+two[:-8]);attempt('partial_journal',False)
    restore()
    (d/'decisions.ndjson').write_bytes(header+one);attempt('journal_behind',False)
    restore()
    (d/'decisions.ndjson').unlink();attempt('legacy_or_missing_journal',False)
    restore()
    obj=json.loads(two);obj['votes']=obj['votes'][:-1]
    (d/'decisions.ndjson').write_bytes(header+one+json.dumps(obj).encode()+b'\n');attempt('incomplete_quorum',False)
    restore()
    obj=json.loads(two);obj['votes'][1]=obj['votes'][0]
    (d/'decisions.ndjson').write_bytes(header+one+json.dumps(obj).encode()+b'\n');attempt('repeated_signer',False)
    restore()
    obj=json.loads(two);obj['state_root']='0'*64
    (d/'decisions.ndjson').write_bytes(header+one+json.dumps(obj).encode()+b'\n');attempt('replay_mismatch',False)
    restore()
    (d/'state.json.tmp').write_bytes(b'{"incomplete":')
    attempt('incomplete_tmp',False);(d/'state.json.tmp').unlink()
    restore()
    (d/'events.ndjson').write_bytes(b''.join(line for line in events.splitlines(keepends=True)
        if not (json.loads(line)['type']=='COMMITTED' and json.loads(line)['height']=='2')))
    obj=attempt('unreported_last_decision',True)
    must([e for e in obj['events'] if e['event']=='COMMITTED']==[dict(event='COMMITTED',height='2')],'repair notification')
    restore()
    (d/'events.ndjson').write_bytes(events+json.dumps(dict(identity_id='v1',type='DECIDED',height='3',state_root='0'*64)).encode()+b'\n')
    attempt('trace_ahead',False)

def compare(work):
    for r in range(1,7):
        for f in ([False,True] if r%2 else [True,False]):
            check_clean(work/(str(r)+'-'+str(f)),f,r)

if __name__=='__main__':
    choices=['smoke','clean','faults','longrun','storage','pairs']
    job=sys.argv[1] if len(sys.argv)>1 else 'smoke'
    must(job in choices,'available jobs: '+str(choices))
    report('environment',node=subprocess.check_output([node,'-v'],text=True).strip(),windows=platform.version(),
           python=platform.python_version(),archive=EXPECTED,sources={f.name:sha(f.read_bytes()) for f in sorted(COPY.rglob('*.mjs'))})
    with tempdir() as tmp:
        w=Path(tmp)
        try:
            dict(smoke=smoke,clean=check_clean,faults=fault_cases,longrun=longrun,storage=storage_checks,pairs=compare)[job](w)
        except Exception:
            dump(w)
            raise
