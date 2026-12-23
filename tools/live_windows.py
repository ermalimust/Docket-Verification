"""Standalone Windows four-process check, no old archive or external connection.
Run from an unpacked verification package: python -X utf8 -B tools/live_windows.py
This runs only the bundled local test fixture under disposable OS directories.
"""
from contextlib import contextmanager,ExitStack
from pathlib import Path
import ctypes,hashlib,http.client,json,os,secrets,shutil,socket,subprocess,sys,tempfile,time
from ctypes import wintypes
root=Path(__file__).resolve().parents[1];src=root/'code'
node=shutil.which('node.exe')
base=19241
def require(ok,msg):
    if not ok:raise RuntimeError(msg)
def emit(**r):print(json.dumps(r,separators=(',',':')),flush=True)
def digest(b):return hashlib.sha256(b).hexdigest()
def load(path):return json.loads(path.read_bytes())
def wait(f,seconds=30):
    until=time.monotonic()+seconds
    while time.monotonic()<until:
        try:
            seen=f()
            if seen:return seen
        except (OSError,http.client.HTTPException):pass
        time.sleep(.025)
    raise TimeoutError('local fixture timed out')
def free():
    with ExitStack() as stack:
        for i in range(4):
            s=stack.enter_context(socket.socket());s.bind(('127.0.0.1',base+i))
@contextmanager
def reader(f,share):
    lib=ctypes.WinDLL('kernel32',use_last_error=True)
    op=lib.CreateFileW
    op.restype=wintypes.HANDLE
    op.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    close=lib.CloseHandle
    close.argtypes=[wintypes.HANDLE];close.restype=wintypes.BOOL
    handle=op(str(f),0x80000000,share,None,3,128,None)
    if handle==ctypes.c_void_p(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    try:yield
    finally:require(close(handle),'handle release')
def checked_sources():
    m=load(root/'audit/event_guard.json')
    for path,h in m['sha256'].items():
        require(digest((src/path).read_bytes())==h['measured'] and
                digest((src/'guarded'/path).read_bytes())==h['guarded'],'source drift '+path)
    return m['sha256']['experiments/code/bft_prototype/replica.mjs']
def seed(wd,env):
    free()
    ex=wd/'experiments'
    shutil.copytree(src/'guarded/experiments',ex)
    shutil.copyfile(src/'hold_gate.mjs',wd/'hold_gate.mjs')
    template=(ex/'runners/run_censorship_network.mjs').read_text(encoding='utf8')
    stop='const finalStatuses = await waitFor'
    prep='auto_drive_until_height: TARGET_HEIGHT.toString()'
    require(template.count(stop)==template.count(prep)==1,'fixture changed')
    # Preserve the original expiration and limit only the auto-driver.
    start=template.split(stop)[0].replace(prep,'auto_drive_until_height: "1189"')
    start+="""
    await waitFor(async()=>{
      const s=await statuses();
      return s.every(x=>x.ready && x.height==="1189")?s:false;
    },180000,"1189");
} finally { await stopAll(); }
"""
    (ex/'runners/create_prefix.mjs').write_text(start,encoding='utf8')
    x=subprocess.run([node,'experiments/runners/create_prefix.mjs'],cwd=wd,env=env,capture_output=True,timeout=210)
    require(x.returncode==0,'failed to obtain the isolated four-process history')
    rd=ex/'runs/rc7/censorship-network-01/run'
    ids=['v1','v2','v3','v4']
    imgs=[(rd/v/'state.json').read_bytes() for v in ids]
    require(len(set(imgs))==1 and json.loads(imgs[0])['height']=='1189','seed images')
    for n,v in enumerate(ids):
        cfg=load(rd/(v+'.config.json'))
        require(cfg['identity_id']==v and cfg['port']==base+n and cfg['data_dir']==str(rd/v) and
            cfg.get('bind_host','127.0.0.1')=='127.0.0.1' and len(cfg['peers'])==4 and
            all(p=={'identity_id':ids[i],'port':base+i} for i,p in enumerate(cfg['peers'])),'not our test network')
    return rd,ids

class Session:
    def __init__(self,wd,rd,ids,env):
        self.wd,self.rd,self.ids=wd,rd,ids
        self.auth=secrets.token_urlsafe(32)
        self.env=env|{'ACCUCHAIN_CONTROL_TOKEN':self.auth}
        self.children=[]
    def call(self,n,op,expected=(200,)):
        con=http.client.HTTPConnection('127.0.0.1',base+n,timeout=6)
        try:
            view=op=='status'
            con.request('GET' if view else 'POST','/status' if view else '/control/'+op,
                body=None if view else b'{}',headers={'Connection':'close','Authorization':'Bearer '+self.auth,'Content-Type':'application/json'})
            res=con.getresponse();v=json.loads(res.read())
            require(res.status in expected,'unexpected '+op+' response '+str(res.status))
            return v
        finally:con.close()
    def rows(self):
        require(all(p.poll() is None for p in self.children),'premature child exit')
        return [self.call(i,'status') for i in range(4)]
    def start(self,barrier=None):
        free()
        require(not self.children,'existing local processes')
        for i,name in enumerate(self.ids):
            cfg=self.rd/(name+'.config.json')
            args=[node];env=self.env
            if i==0 and barrier:
                args+=['--import','./hold_gate.mjs']
                env=env|{'WAIT_FOR_EVENT':barrier}
            args+=['experiments/code/bft_prototype/replica.mjs','--config',str(cfg)]
            self.children.append(subprocess.Popen(args,cwd=self.wd,env=env,stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,stderr=subprocess.PIPE))
        time.sleep(.25)
        return wait(self.rows,60)
    def stop(self):
        failures=[]
        for i,p in enumerate(self.children):
            if p.poll() is None:
                try:self.call(i,'stop')
                except Exception:pass
        for p in self.children:
            try:p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                p.terminate();p.wait(timeout=8)
                failures.append('unresponsive child')
            if p.returncode:failures.append('child exit '+str(p.returncode))
            p.stderr.close()
        self.children=[]
        require(not failures,str(failures))

def demo(wd,repeats):
    from concurrent.futures import ThreadPoolExecutor
    pins=checked_sources()
    env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
    rd,ids=seed(wd,env)
    frozen={p:p.read_bytes() for i in ids for p in [rd/i/name for name in ('state.json','decisions.ndjson','events.ndjson','metrics.json')]}
    emit(test='fixture',height=1189,replicas=4,replica_source=pins,hash=digest(frozen[rd/'v1/state.json']),
         node=subprocess.check_output([node,'-v'],text=True).strip(),windows=sys.getwindowsversion().build,
         script=digest(Path(__file__).read_bytes()),barrier=digest((src/'hold_gate.mjs').read_bytes()))
    def imgs():return [(rd/v/'state.json').read_bytes() for v in ids]
    def common(rows,h):
        return all(s['ready'] and s['height']==s['persisted_height']==s['journal_height']==str(h) for s in rows)
    marker=wd/'at-append';release=wd/'handle-open'
    leader=rd/'v1'
    tests=[('measured','DECIDED'),('guarded','DECIDED'),('guarded','COMMITTED'),
           ('guarded','rename'),('guarded','normal')]
    for rep in range(1,repeats+1):
        for version,site in tests if rep%2 else reversed(tests):
            for p,b in frozen.items():p.write_bytes(b)
            for mark in (marker,release):
                if mark.exists():mark.unlink()
            require(not (leader/'state.json.tmp').exists(),'test isolation')
            rel='experiments/code/bft_prototype/replica.mjs'
            shutil.copyfile((src if version=='measured' else src/'guarded')/rel,wd/rel)
            require(digest((wd/rel).read_bytes())==pins[version],'wrong version')
            session=Session(wd,rd,ids,env)
            event=site in ('DECIDED','COMMITTED')
            try:
                first=session.start(site if event else None)
                require(common(first,1189) and all(s['current_proposer']=='v1' for s in first),'preconditions')
                auth=first[0]['authorization_hash']
                def condition():
                    rows=session.rows()
                    if not common(rows[1:],1190):return None
                    if site=='normal':
                        if not common(rows,1190):return None
                    elif rows[0]['ready']:return None
                    return rows
                with ExitStack() as stack:
                    worker=stack.enter_context(ThreadPoolExecutor(1))
                    if site=='rename':stack.enter_context(reader(leader/'state.json',3))
                    active=worker.submit(session.call,0,'drive',(200,503))
                    if event:
                        wait(marker.exists,12)
                        require(wait(lambda:marker.read_text()==site,5),'event barrier')
                        # Share read+delete, deny write. No other file is held here.
                        stack.enter_context(reader(leader/'events.ndjson',5))
                        release.write_bytes(b'ok')
                    rows=wait(condition,18)
                    active.result(timeout=15)
                    if site!='normal':
                        require(session.call(0,'drive',(503,))['ready']==False,'not quarantined')
                        require(rows[0]['recovery_required'],'missing recovery flag')
                    session.stop()
                a=rows[0]
                files=imgs();expected=1189 if version=='measured' or site=='rename' else 1190
                require(int(a['persisted_height'])==expected==int(load(leader/'state.json')['height']),'installed image')
                require(int(a['journal_height'])==(1189 if version=='measured' else 1190),'journal height')
                require(len(set(files[1:]))==1 and json.loads(files[1])['height']=='1190','peer files')
                if event:
                    require(not any(e['type']=='COMMITTED' and e['height']=='1190' for e in
                        [json.loads(l) for l in (leader/'events.ndjson').read_bytes().splitlines()]),'observed blocked write')
                reason=a.get('storage_error',{})
                if site!='normal':
                    require(reason.get('code') in ('EPERM','EACCES','EBUSY','EIO','UNKNOWN'),'unmapped Windows failure '+str(reason.get('code')))
                if site=='rename':require(reason['stage']=='rename','not rename')
                if site=='COMMITTED':require(reason['stage']=='commit_event','not observation')
                if site=='DECIDED':require(reason['stage']==('decision_event' if version=='measured' else 'readback'),'not intent')
                data=dict(test='windows_sharing',repeat=rep,source=version,site=site,
                    code=reason.get('code'),stage=reason.get('stage'),installed=expected,recorded=int(a['journal_height']),
                    halted=not a['ready'],others=1190)
                for step in range(2):
                    boot=session.start()
                    require(all(t['authorization_hash']==auth for t in boot),'authorization')
                    if version=='measured':
                        require(common(boot[:1],1189) and common(boot[1:],1190) and boot[0]['current_proposer']=='v1'
                            and all(s['current_proposer']=='v4' for s in boot[1:]),'stale result changed')
                    else:
                        require(common(boot,1190) and all(s['current_proposer']=='v4' for s in boot),'verified restart')
                        require(imgs()==[files[1]]*4,'image disagreement')
                        receipts=[x for x in [json.loads(l) for l in (leader/'events.ndjson').read_bytes().splitlines()]
                                  if x['type']=='COMMITTED' and x['height']=='1190']
                        require(len(receipts)==1 and bool(receipts[0].get('recovered'))==(site!='normal'),'commit count')
                    if not step:session.stop()
                if version=='measured':
                    emit(**data,restarts=2,outcome='stale',next_local='v1',next_peer='v4',advanced=False)
                else:
                    session.call(3,'drive')
                    wait(lambda:common(session.rows(),1191),20)
                    require(len(set(imgs()))==1 and not (leader/'state.json.tmp').exists(),'post-restart files')
                    def trace(v):
                        ev=[json.loads(l) for l in (rd/v/'events.ndjson').read_bytes().splitlines()]
                        return [tuple(x[k] for k in ('height','proposer','round','proposal_digest','state_root'))
                                for x in ev if x['type']=='COMMITTED']
                    logs=[trace(v) for v in ids]
                    require(len(logs[0])==1191 and logs[0][-1][1]=='v4' and
                        all(x==logs[0] for x in logs[1:]),'common execution')
                    emit(**data,restarts=2,outcome='consistent',next_local='v4',next_peer='v4',
                         observations=1,advanced=True,final=1191,final_digest=digest(imgs()[0]))
            finally:session.stop()
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('--repeats',type=int,choices=(1,2,3),default=1)
    a=p.parse_args()
    require(sys.platform=='win32' and node,'Windows with Node.js required')
    tmp=Path(tempfile.gettempdir()).resolve()
    require('onedrive' not in str(tmp).lower() and not tmp.is_relative_to(root),'use a separate nonsynchronized temporary directory')
    with tempfile.TemporaryDirectory(prefix='dkt_os_',dir=tmp) as t:
        wd=Path(t).resolve()
        require(wd.parent==tmp and wd.name.startswith('dkt_os_') and not list(wd.iterdir()),'unexpected temporary directory')
        demo(wd,a.repeats)
