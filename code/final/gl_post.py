"""Full repeat of the local G/L design. Measure with the identical prototypes,
generator, duration and ordering from gl.py. Record the command to stop after
measurement. Preserve the exact terminal 'replica stopping' notification.
Do not tolerate storage failure, pre-stop errors, other drive errors, timeout
errors, journal divergence or unclean exits. Only for local lab processes.
"""
from pathlib import Path
from contextlib import ExitStack
from datetime import datetime
import json,gzip,sys,tempfile,os,time,socket,subprocess,argparse
import gl
from kit import stage,names,read,need,readiness,clean_env
from evaluate import emit
base_plan=gl.plan

def plan():
    p=base_plan()
    for f in [Path(__file__).resolve(),gl.here.parent/'locked/provision.mjs']:
        p['files'][f.relative_to(gl.here.parent).as_posix()]=gl.sha(f)
    p['shutdown']='only the final automatic drive refused after a local stop command'
    return p

def inspect_events(name,events,stop,exited):
    alarms=[(i,e)for i,e in enumerate(events) if e['type'] in ('PERSIST_FAILED','AUTO_DRIVE_ERROR','TIMEOUT_ERROR')]
    if not alarms:return None
    i,e=alarms[0]
    need(len(alarms)==1 and i+1==len(events) and e['type']=='AUTO_DRIVE_ERROR'
         and e.get('identity_id')==name and e.get('message')=='replica stopping'
         and stop<=e['ts_ms']<=exited,'storage, timeout or drive error outside terminal condition')
    return dict(identity_id=name,type=e['type'],message=e['message'],ts_ms=e['ts_ms'],ordinal=i+1,events=len(events))

def validate(d):
    info=d['shutdown']
    end=round(1000*datetime.fromisoformat(d['results']['timing']['measurement_ended_at_utc'].replace('Z','+00:00')).timestamp())
    need(end<info['stop_command_ms']<=info['exited_ms'],'stop order')
    seen=set()
    for e in info['notes']:
        role=e['identity_id']
        need(role in names and role not in seen and e['ordinal']==e['events'] and e['events']>1 and
             e['type']=='AUTO_DRIVE_ERROR'and e['message']=='replica stopping'and
             info['stop_command_ms']<=e['ts_ms']<=info['exited_ms'],'unexpected terminal event')
        seen.add(role)
    return len(seen)

def snapshot(root,dest,stop_ms,exited_ms):
    # Export only public witness material. Never export configs, host lists,
    # private files, control credentials, URL-bearing events or raw process logs.
    gen=read(root/'loadgen/genesis.json')
    out={'genesis':gen,'roles':[], 'shutdown':{'stop_command_ms':stop_ms,'exited_ms':exited_ms,'notes':[]}}
    for name in names:
        home=root/name/'data'
        events=[json.loads(row) for row in (home/'events.ndjson').read_bytes().splitlines()]
        note=inspect_events(name,events,stop_ms,exited_ms)
        if note:out['shutdown']['notes'].append(note)
        commits=[(e['height'],e['state_root'],e['proposal_digest']) for e in events if e['type']=='COMMITTED']
        log=[json.loads(row) for row in (home/'decisions.ndjson').read_bytes().splitlines()]
        state=read(home/'state.json')
        need(len(commits)==len(log)-1==int(state['height']) and commits[-1][1]==state['state_root'],'decision / event / snapshot drift')
        out['roles'].append(dict(id=name,log=log,commits=commits,state=state))
    lg=root/'loadgen/result'
    for f,key in [('readiness.json','first'),('at-rest-request.json','last'),('version.json','version')]:out[key]=read(lg/f)
    out['results']=read(lg/'OPENLOOP_RESULTS.ndjson')
    out['attempts']=[json.loads(row) for row in (lg/'attempts.ndjson').read_bytes().splitlines()]
    validate(out)
    b=json.dumps(out,separators=(',',':')).encode()
    for bad in (b'private_key_pem',b'control_token',b'http://',b'https://',b'127.0.0.1',b'PRIVATE KEY'):
        need(bad not in b,'nonpublic field in export')
    with dest.open('xb') as f:f.write(gzip.compress(b,compresslevel=5,mtime=0))
    print('Public archive',len(out['attempts']),'attempts',len(out['roles']),'decision journals',flush=True)
def pilot(a):
    if a.output.exists():raise ValueError('new evidence path required')
    with ExitStack() as stack:
        for i in range(7):
            s=stack.enter_context(socket.socket())
            if hasattr(socket,'SO_EXCLUSIVEADDRUSE'):s.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            s.bind(('127.0.0.1',19400+i))
    with tempfile.TemporaryDirectory(prefix='DocketLocal_',dir=a.scratch) as tmp:
        root=Path(tmp)/'kit';stage(root,a.profile)
        load=root/'loadgen';procs=[]
        def command(mode,*args):
            subprocess.run([sys.executable,'-B','role.py',mode,*args],cwd=load,check=True,env=clean_env(),timeout=a.warmup+a.seconds+70)
        try:
            for k in names:
                r=root/k;env=dict(clean_env(),ACCUCHAIN_CONTROL_TOKEN=(r/'control-token.txt').read_text().strip())
                need(read(r/'config.json')['bind_host']=='127.0.0.1','loopback only')
                if a.profile=='L':subprocess.run(['node','provision.mjs','config.json'],cwd=r,env=env,check=True)
                proc=subprocess.Popen(['node','experiments/code/bft_prototype/replica.mjs','--config','config.json'],
                    cwd=r,env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                procs.append(proc)
            deadline=time.monotonic()+15
            while time.monotonic()<deadline:
                need(all(p.poll() is None for p in procs),'validator did not start')
                try:readiness((load/'targets.txt').read_text().strip().split(','),read(load/'genesis.json'),a.profile)
                except OSError:time.sleep(.1);continue
                break
            command('check')
            command('run','--warmup',str(a.warmup),'--seconds',str(a.seconds),'--campaign','local-'+a.profile.lower()+'-admission')
            stop_ms=time.time_ns()//1000000
            command('stop')
            for p in procs:need(p.wait(timeout=12)==0,'unclean exit')
            snapshot(root,a.output,stop_ms,time.time_ns()//1000000)
        finally:
            for p in procs:
                if p.poll() is None:p.kill()
                p.wait(timeout=8)

def audit(folder,write,node):
    gl.describe(folder,write,node)
    logs=list(map(json.loads,(folder/'runs.ndjson').read_bytes().splitlines()))
    results=[]
    for z in logs:
        need(z['status']=='ok','failed repeat')
        d=gl.readrun(folder/z['file'])
        notes=validate(d)
        results.append(dict(rep=z['rep'],arm=z['arm'],terminal_events=notes))
    status=dict(series=results,terminal_events=sum(z['terminal_events'] for z in results),
                by_profile={a:sum(z['terminal_events']for z in results if z['arm']==a)for a in 'GL'})
    emit(folder,'shutdown.json',(json.dumps(status,indent=2)+'\n').encode(),write)
    print('Final automatic drive refused after stopping',status['by_profile'])

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['run','audit'])
    p.add_argument('folder',type=Path)
    p.add_argument('--scratch',type=Path)
    p.add_argument('--write',action='store_true')
    p.add_argument('--node',action='store_true')
    a=p.parse_args()
    gl.plan=plan;gl.pilot=pilot
    if a.mode=='run':gl.run(a.folder,a.scratch)
    else:audit(a.folder,a.write,a.node)
