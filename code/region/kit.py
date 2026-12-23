"""Offline seven-validator role staging and a loopback-only admission test.
Never contacts cloud APIs, SSH or any external host. Use a short non-synced drive.
"""
from pathlib import Path
import os,sys,subprocess,hashlib,tempfile,time,shutil,json,socket,ipaddress,argparse,gzip
from contextlib import ExitStack
from role import need,read,digest,readiness
here=Path(__file__).resolve().parent
names=['v'+str(i) for i in range(1,8)]
def clean_env():
    return {k:v for k,v in os.environ.items() if k.upper() in {'PATH','SYSTEMROOT','WINDIR','TEMP','TMP','USERPROFILE','COMSPEC','PATHEXT','LOCALAPPDATA','LANG','HOME','TZ'}}
def layout(inventory):
    raw=inventory.read_bytes()
    obj=json.loads(raw.decode('utf-16' if raw[:2] in [b'\xff\xfe',b'\xfe\xff'] else 'utf-8-sig'))
    rows=obj['validators']+[obj['loadgen']]
    labels=names+['loadgen'];regions=['beijing']*3+['shanghai']*2+['shenzhen']*2+['beijing']
    need(len(rows)==8,'seven validators and one independent load generator')
    hosts=[]
    networks=[ipaddress.IPv4Network(n) for n in ['10.0.0.0/8','172.16.0.0/12','192.168.0.0/16']]
    for row,k,city in zip(rows,labels,regions):
        ip=ipaddress.IPv4Address(row['host'])
        need(row['id']==k and row['region']==city and any(ip in net for net in networks),'invalid role, region or address')
        hosts.append(str(ip))
    need(len(set(hosts))==8,'each role requires a distinct address')
    return hosts
def place(src,dest):
    dest.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    need(not dest.exists(),'refusing to replace a role input')
    shutil.copyfile(src,dest)
    if dest.suffix!='.mjs':dest.chmod(0o600)
def stage(root,profile,inventory=None):
    root=root.resolve();need('onedrive' not in str(root).lower() and not root.exists(),'fresh local private destination required')
    src=here.parent/('guarded' if profile=='G' else 'locked')/'experiments'
    local=inventory is None
    hosts=layout(inventory) if not local else None
    root.mkdir(parents=True,mode=0o700)
    core=['code/reference_model/reference_model.mjs','code/common/canonical_json.mjs','runners/control_auth.mjs']
    replica=['code/bft_prototype/'+s+'.mjs' for s in ['checkpoint','network_crypto','replica']+(['flight'] if profile=='L' else [])]
    with tempfile.TemporaryDirectory(dir=root,prefix='fresh-') as tmp:
        temp=Path(tmp);cfg=temp/'cfg'
        for k in core:place(src/k,temp/'experiments'/k)
        generator='runners/gen_distributed_configs.mjs'
        place(here/generator,temp/'experiments'/generator)
        args=['--local','--n','7'] if local else ['--ips',','.join(hosts[:7])]
        subprocess.run(['node',temp/'experiments'/generator,*args,'--timeout-ms','1500','--port','19400','--out',cfg],env=clean_env(),check=True,capture_output=True)
        genesis=read(cfg/'genesis.json');policy=read(cfg/'policy-key.json')
        need(len(genesis['gamma']['validators'])==7 and int(genesis['gamma']['q'])==5 and int(genesis['gamma']['f'])==2,'static profile')
        for role in names+['loadgen']:
            folder=root/role;folder.mkdir(mode=0o700)
            for k in core+([] if role=='loadgen' else replica):place(src/k,folder/'experiments'/k)
            place(here/'role.py',folder/'role.py');place(cfg/'control-token.txt',folder/'control-token.txt')
            if role=='loadgen':
                for k in ['targets.txt','policy-key.json','genesis.json']:place(cfg/k,folder/k)
                k='runners/run_openloop_loadgen.mjs';place(here/k,folder/'experiments'/k)
            else:
                place(cfg/(role+'.config.json'),folder/'config.json')
                conf=read(folder/'config.json')
                need(conf['identity_id']==role and conf['genesis_state']==genesis and conf['data_dir']=='./data' and conf['max_block_work']=='20','wrong role or experiment setting')
                need(conf['bind_host']==('127.0.0.1' if local else hosts[names.index(role)]),'listener must match the assigned interface')
                if profile=='L':place(src.parent/'provision.mjs',folder/'provision.mjs')
            hashes={p.relative_to(folder).as_posix():digest(p) for p in sorted(folder.rglob('*')) if p.is_file()}
            (folder/'manifest.json').write_text(json.dumps(dict(role=role,profile=profile,local=local,issuer=policy['public_key_pem'],hashes=hashes),indent=2)+'\n')
    print('Staged',profile,'loopback' if local else 'offline','8 roles, new identities',flush=True)
def snapshot(root,dest):
    # Export only public witness material. Never export configs, host lists,
    # private files, control credentials, URL-bearing events or raw process logs.
    gen=read(root/'loadgen/genesis.json')
    out={'genesis':gen,'roles':[]}
    for name in names:
        home=root/name/'data'
        events=[json.loads(row) for row in (home/'events.ndjson').read_bytes().splitlines()]
        bad=[e['type'] for e in events if e['type'] in ['PERSIST_FAILED','AUTO_DRIVE_ERROR','TIMEOUT_ERROR']]
        if bad:
            trouble=[e for e in events if e['type'] in bad]
            print('collector stop',name,len(trouble),[(r['type'],r.get('message','')[:80],r.get('stage',''),r['ts_ms']) for r in trouble[:3]],'last event',events[-1]['type'],events[-1]['ts_ms'],flush=True)
            raise ValueError('replica reported storage or drive errors')
        commits=[(e['height'],e['state_root'],e['proposal_digest']) for e in events if e['type']=='COMMITTED']
        log=[json.loads(row) for row in (home/'decisions.ndjson').read_bytes().splitlines()]
        state=read(home/'state.json')
        need(len(commits)==len(log)-1==int(state['height']) and commits[-1][1]==state['state_root'],'decision / event / snapshot drift')
        out['roles'].append(dict(id=name,log=log,commits=commits,state=state))
    lg=root/'loadgen/result'
    for f,key in [('readiness.json','first'),('at-rest-request.json','last'),('version.json','version')]:out[key]=read(lg/f)
    out['results']=read(lg/'OPENLOOP_RESULTS.ndjson')
    out['attempts']=[json.loads(row) for row in (lg/'attempts.ndjson').read_bytes().splitlines()]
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
            command('stop')
            for p in procs:need(p.wait(timeout=12)==0,'unclean exit')
            snapshot(root,a.output)
        finally:
            for p in procs:
                if p.poll() is None:p.kill()
                p.wait(timeout=8)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['stage','pilot','snapshot']);p.add_argument('output',type=Path)
    p.add_argument('--inventory',type=Path);p.add_argument('--roles',type=Path);p.add_argument('--scratch',type=Path)
    p.add_argument('--profile',choices=['G','L'],default='G');p.add_argument('--seconds',type=int,default=60);p.add_argument('--warmup',type=int,default=20)
    a=p.parse_args()
    if a.mode=='stage':stage(a.output,a.profile,a.inventory)
    elif a.mode=='pilot':
        need(a.inventory is None and a.roles is None,'pilot uses fresh local peers only')
        pilot(a)
    else:
        need(a.roles is not None,'set --roles to the controlled collection directory')
        snapshot(a.roles,a.output)
