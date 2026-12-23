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
node=shutil.which('node.exe')
env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
def extract(work):
    ex=work/'experiments'
    for path in files:
        f=ex/path
        f.parent.mkdir(parents=True,exist_ok=True)
        with f.open('xb') as stream:stream.write(entry(path))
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
def original():
    st=[entry(base+'run/'+i+'/state.json') for i in ids]
    must(len(set(st))==1 and json.loads(st[0])['state_root']==orig['state_root'],'final states')
    met=[j(base+'run/'+i+'/metrics.json') for i in ids]
    print('Historic result, final disk height, unique file hashes, commit counters',orig['status'],json.loads(st[0])['height'],len(set(map(sha,st))),[m['commits'] for m in met],flush=True)
    restart=j(rc+'restart-smoke-01/RESULT.json')
    before=j(rc+'network-smoke-01/RESULT.json')
    print('Historical restart', restart['status'],restart['recovered_height'],restart['post_restart_committed_height'],restart['recovered_state_root']==before['height_2_state_root'],flush=True)
    failed=[(k+1,r['ts_ms']) for k,r in enumerate(records(initial[0])) if r['type']=='REQUEST_REJECTED' and 'EPERM' in r.get('error','') and 'rename' in r['error']]
    must(len(failed)==1 and failed[0][0]==7134,'historical error not found')
    print('Original rename error at',failed,'state sha256',sha(st[0]),flush=True)
    print('Original v1 line 7134 rename failure, neighboring heights:',[(i+1,r.get('height')) for i,r in enumerate(records(initial[0])) if 7130<i<7141 and r['type']=='COMMITTED'],flush=True)
    print('Runtime',subprocess.check_output([node,'-v'],text=True).strip(),sys.getwindowsversion().build,flush=True)

def clean_case(work,smoke=True):
    ex=extract(work)
    if smoke:
        ports_free(19101)
        run(work,['experiments/runners/run_network_smoke.mjs'])
        run(work,['experiments/runners/run_restart_smoke.mjs'])
        result=json.loads((ex/rc/'restart-smoke-01/RESULT.json').read_text())
        first=json.loads((ex/rc/'network-smoke-01/RESULT.json').read_text())
        must(result['recovered_state_root']==first['height_2_state_root'] and result['authorization_hash']==first['authorization_hash'],'2 to 3')
        print("Fresh four-node smoke + restart",result['status'],result['recovered_height'],result['post_restart_committed_height'],flush=True)
    ports_free(19241)
    run(work,['experiments/runners/run_censorship_network.mjs'])
    logdir=ex/base/'run'
    report=json.loads((ex/base/'result.json').read_text())
    checked=0
    exceptions=[]
    exact=[]
    for name in ids:
        logs=(logdir/name/'events.ndjson').read_bytes()
        rows=[seqkey(e) for e in commits(logs)]
        must(len(rows)==2000,'fresh commit count')
        checked+=sum(x==y for x,y in zip(rows,truth))
        exceptions.extend(e['type'] for e in records(logs) if 'rename' in str(e.get('error','')))
        exact.append(sha((logdir/name/'state.json').read_bytes())==sha(entry(base+'run/'+name+'/state.json')))
    print('Clean network',report['status'],'elapsed ms',report['elapsed_ms'],'matched records',checked,
          'rename errors',len(exceptions),'exact terminal file matches',sum(exact),flush=True)
    must(report['status']=='PASS' and not exceptions and checked==8000 and all(exact),'reference match')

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
    print("Checkpoint: 4 x 1189 commits match original per-height records",flush=True)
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
    def __init__(self,work,rd):
        self.work=work
        self.rd=rd
        self.token=secrets.token_urlsafe(32)
        self.children=[]
    def call(self,i,op):
        post=op!='status'
        h=http.client.HTTPConnection('127.0.0.1',19241+i,timeout=3)
        try:
            h.request('POST' if post else 'GET','/control/'+op if post else '/status',
                      b'{}' if post else None,{'Authorization':'Bearer '+self.token,
                      'Connection':'close','Content-Type':'application/json'})
            resp=h.getresponse()
            ans=json.loads(resp.read())
            must(resp.status==200,op+' not accepted')
            return ans
        finally:h.close()
    def status(self,expected=None):
        until=time.monotonic()+10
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
        ports_free(19241)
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
        try:ports_free_first.bind(('127.0.0.1',19241))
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
def checks(work,rd,repetitions=3):
    backup=disk(rd)
    must(len(set(backup))==1 and states(backup)==[1189]*4,'checkpoint bytes')
    v1=rd/'v1'
    normal={}
    total=Counter()
    cases=[('none',False,'all'),('other',False,'all'),('allow',False,'all'),
                                  ('deny',False,'all'),('deny',True,'all'),
                                  ('deny',False,'v1'),('deny',True,'v1')]
    if '--single' in sys.argv:cases=cases[-2:]
    for rep in range(1,repetitions+1):
        for mode,advance,who in cases:
            for name,b in zip(ids,backup):
                (rd/name/'state.json').write_bytes(b)
            net=Local(work,rd)
            try:
                verify(net.start(),[1189]*4)
                mark=(v1/'events.ndjson').stat().st_size
                held=v1/('metrics.json' if mode=='other' else 'state.json')
                with reader(held,'allow' if mode=='other' else mode):
                    s=net.step(1190)
                    verify(s,[1190]*4)
                    saved=disk(rd)
                    tmpfile=v1/'state.json.tmp'
                    pending=tmpfile.read_bytes() if tmpfile.exists() else None
                trace=records((v1/'events.ndjson').read_bytes()[mark:])
                errors=[e['error'] for e in trace if e['type']=='REQUEST_REJECTED' and 'rename' in e.get('error','')]
                must([e['height'] for e in trace if e['type']=='COMMITTED']==['1190'],'one 1190 event')
                must(len(set(saved[1:]))==1,'three other snapshots')
                if mode=='none' and rep==1:normal[1190]=saved[1]
                must(saved[1:]==[normal[1190]]*3,'other snapshots match control')
                if mode in ('deny','allow'):
                    must(len(errors)==1 and 'EPERM' in errors[0],'expected EPERM on temporary handle test')
                    must(saved[0]==backup[0] and pending==normal[1190],'stale primary and current temp')
                else:
                    must(not errors and saved[0]==normal[1190] and pending is None,'normal disk')
                after=[1190]*4
                if advance:
                    verify(net.step(1191),[1191]*4)
                    after=[1191]*4
                    must(len(set(disk(rd)))==1,'continued snapshots')
                elif mode in ('deny','allow'):
                    after[0]=1189
                was=disk(rd)
                if who=='all':
                    net.stop() # native /control/stop does not flush state on exit
                    must(disk(rd)==was,'shutdown changed committed files')
                    restored=net.start()
                else:
                    restored=net.restart_first()
                    time.sleep(1)
                    verify(net.status(),after)
                verify(restored,after)
                must(disk(rd)==was,'fresh load serialization mismatch')
                if mode in ('deny','allow') and not advance:
                    must(not tmpfile.exists(),'startup should replace leftover temp')
                if mode not in ('deny','allow'):
                    verify(net.step(1191),[1191]*4)
                    if mode=='none' and rep==1:normal[1191]=disk(rd)[0]
                if after[0]!=1189:
                    must(disk(rd)==[normal[1191]]*4,'1191 continuation differs')
                print(json.dumps(dict(repetition=rep,restart=who,reader=mode,memory_after_1190=[int(r["height"]) for r in s],continue_before_restart=advance,
                      rename_errors=len(errors),primary_after_1190=states(saved),
                      tmp_at_capture=int(json.loads(pending)['height']) if pending else None,
                      reload=[int(r['height']) for r in restored],next_proposer=[r['current_proposer'] for r in restored],
                      root_prefix_on_reload=[r['state_root'][:16] for r in restored],
                      checked_root_and_authorization=True,full_state_1191=after[0]!=1189)),flush=True)
                total[(mode,advance,who)]+=1
            finally:
                time.sleep(0.30) # let in-flight responses finish before tearing down this case
                net.stop()
    print("Completed groups",dict(total),flush=True)


def audit_writes(work):
    # Instrument the scratch copy only. Never use this run for timing estimates.
    ex=extract(work)
    replica=ex/files[0]
    code=replica.read_text(encoding='utf-8')
    anchor="fs.renameSync(temp, statePath);"
    must(code.count(anchor)==1,'rename marker')
    hook=r"""
  const snapshot = fs.readFileSync(statePath, 'utf8');
  const reloaded = JSON.parse(snapshot);
  if (snapshot !== JSON.stringify(state, null, 2) + "\n" || stateRoot(reloaded) !== state.state_root)
    throw new Error('readback mismatch');
  event('TEST_READBACK_OK', {height: reloaded.height, state_root: reloaded.state_root});"""
    replica.write_text(code.replace(anchor,anchor+hook),encoding='utf-8')
    ports_free(19241)
    run(work,['experiments/runners/run_censorship_network.mjs'],180)
    rd=ex/base/'run'
    must(json.loads((ex/base/'result.json').read_text())['status']=='PASS','audited run failed')
    counts=[]
    for name in ids:
        rows=records((rd/name/'events.ndjson').read_bytes())
        must([seqkey(e) for e in rows if e['type']=='COMMITTED']==truth,'audited commit sequence')
        must(not any('rename' in e.get('error','') for e in rows),'audited rename error')
        ok=[(e['height'],e['state_root']) for e in rows if e['type']=='TEST_READBACK_OK' and int(e['height'])>0]
        must(ok==[(r[0],r[-1]) for r in truth],'readback sequence mismatch')
        counts.append(len(ok))
    images=disk(rd)
    must(images==[entry(base+'run/'+n+'/state.json') for n in ids],'terminal bytes')
    replica.write_bytes(entry(files[0])) # restart with the original, uninstrumented code
    net=Local(work,rd)
    try:
        rows=net.start()
        must(disk(rd)==images,'restarted disk mismatch')
        must(all(r['identity_id']==n and int(r['height'])==2000 and r['state_root']==orig['state_root'] and
                 r['authorization_hash']==orig['authorization_hash'] and r['consumed_nullifiers']==4 and
                 r['work_balances']['v1']=='64' and r['scheduler_weights']['v1']=='65' for n,r in zip(ids,rows)),
                 'wrong recovered projection')
        must(len({r['current_proposer'] for r in rows})==1,'terminal proposer mismatch')
        print(json.dumps(dict(verified_readbacks=counts,rename_errors=0,verified_terminal_images=4,
            restored_heights=[int(r['height']) for r in rows],state_root=rows[0]['state_root'],
            authorization_hash=rows[0]['authorization_hash'],next_proposer=[r['current_proposer'] for r in rows])),flush=True)
    finally:net.stop()

if __name__=='__main__':
    original()
    with tempdir() as folder:
        work=Path(folder)
        if '--audit' in sys.argv:
            audit_writes(work/'audit')
            sys.exit(0)
        if '--single' not in sys.argv:clean_case(work/'baseline')
        test=work/'branches'
        rd=checkpoint(test)
        checks(test,rd)
