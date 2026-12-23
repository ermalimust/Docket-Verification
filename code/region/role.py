"""Run from one freshly provisioned role directory. Does not create or access cloud accounts."""
import argparse,os,sys,json,subprocess,hashlib,http.client,shutil,time,platform
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
def need(x,s):
    if not x:raise ValueError(s)
def read(p):return json.loads(Path(p).read_bytes())
def digest(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def environment():
    return dict(os.environ,ACCUCHAIN_CONTROL_TOKEN=Path('control-token.txt').read_text().strip())
def status(peer,stop=False):
    c=http.client.HTTPConnection(peer,timeout=6)
    try:
        if stop:c.request('POST','/control/stop',b'{}',{'Content-Type':'application/json','Authorization':'Bearer '+environment()['ACCUCHAIN_CONTROL_TOKEN']})
        else:c.request('GET','/status')
        res=c.getresponse();s=json.loads(res.read());need(res.status==200,'bad status');return s
    finally:c.close()
def readiness(hosts,genesis,profile,initial=True):
    with ThreadPoolExecutor(7) as pool:ss=list(pool.map(status,hosts))
    need(len(ss)==7 and len(set(hosts))==7,'expected seven independent peers')
    for i,s in enumerate(ss):
        need(s['identity_id']=='v'+str(i+1) and s['ready'] is True and not s.get('recovery_required') and
           s['height']==s['journal_height']==s['persisted_height'],'not ready or inconsistent checkpoint')
        need((s.get('profile')=='L1')==(profile=='L'),'profile mismatch')
        if initial:need(s['height']=='0' and s['state_root']==genesis['state_root'],'use new genesis and data dirs')
    need(len(set(s['authorization_hash'] for s in ss))==1,'authorization mismatch')
    return [dict(identity=s['identity_id'],height=s['height'],root=s['state_root'],authority=s['authorization_hash']) for s in ss]
def start(name,profile):
    cfg=read('config.json')
    need(cfg['identity_id']==name and cfg['data_dir']=='./data','wrong role config')
    need(not Path('data').exists(),'start is for a new cell only')
    if profile=='L':subprocess.run(['node','provision.mjs','config.json'],check=True)
    os.execve(shutil.which('node'),['node','experiments/code/bft_prototype/replica.mjs','--config','config.json'],environment())
def inventory(m):
    # Host-local evidence only. No interface addresses or credential files.
    def info(name,*args):
        if not shutil.which(name):return None
        try:return subprocess.check_output([name,*args],timeout=4,stderr=subprocess.DEVNULL).decode().strip()
        except (OSError,subprocess.SubprocessError):return None
    memory=Path('/proc/meminfo')
    ram=next((int(l.split()[1]) for l in memory.read_text().splitlines() if l.startswith('MemTotal:')),None) if memory.is_file() else None
    print(json.dumps(dict(role=m['role'],profile=m['profile'],local=m['local'],system=platform.system(),arch=platform.machine(),
        release=platform.release(),python=platform.python_version(),node=info('node','--version'),logical_cpu=os.cpu_count(),
        memory_kib=ram,free_disk_bytes=shutil.disk_usage('.').free,ntp=info('timedatectl','show','-p','NTPSynchronized','--value'),
        sysstat=bool(shutil.which('sar')),manifest=digest('manifest.json'))))
def main(a):
    m=read('manifest.json')
    for k,v in m['hashes'].items():need(digest(k)==v,'role file mismatch '+k)
    me=m['role']
    if a.mode=='info':inventory(m);return
    if a.mode=='start':
        need(me!='loadgen','wrong role');start(me,m['profile']);return
    need(me=='loadgen','check, run and stop belong on loadgen')
    hosts=Path('targets.txt').read_text().strip().split(',')
    if a.mode=='stop':
        with ThreadPoolExecutor(7) as pool:ack=list(pool.map(lambda s:status(s,True),hosts))
        need(all(z.get('ok') for z in ack),'missing stop acknowledgments')
        return
    g=read('genesis.json')
    need(read('policy-key.json')['public_key_pem']==m['issuer'],'policy key mismatch')
    first=readiness(hosts,g,m['profile'])
    if a.mode=='check':print(json.dumps(first));return
    need(a.mode=='run' and not Path('result').exists(),'one isolated result per loadgen')
    need(m['local'] or (a.warmup==20 and a.seconds==60),'use the declared regional windows')
    Path('result').mkdir()
    Path('result/readiness.json').write_text(json.dumps(first))
    params=['node','experiments/runners/run_openloop_loadgen.mjs','--targets',','.join(hosts),'--lambdas',str(a.rate),
      '--seconds',str(a.seconds),'--warmup',str(a.warmup),'--tracer-every','25','--out','result','--policy-key','policy-key.json',
      '--campaign-id',a.campaign,'--replicate',str(a.rep)]
    subprocess.run(params,env=environment(),check=True,timeout=a.seconds+a.warmup+60)
    last=readiness(hosts,g,m['profile'],False)
    Path('result/at-rest-request.json').write_text(json.dumps(last))
    Path('result/version.json').write_text(json.dumps(dict(profile=m['profile'],node=subprocess.check_output(['node','--version']).decode().strip(),
        local=m['local'],inputs=m['hashes']['experiments/runners/run_openloop_loadgen.mjs'])))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['info','start','check','run','stop'])
    p.add_argument('--rate',type=int,choices=[10,25,50,100,200,400],default=10)
    p.add_argument('--warmup',type=int,default=20);p.add_argument('--seconds',type=int,default=60)
    p.add_argument('--campaign',default='local-admission');p.add_argument('--rep',type=int,default=1)
    main(p.parse_args())
