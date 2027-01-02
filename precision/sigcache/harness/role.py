"""Restricted stdio worker for disposable, locally owned research testnets."""
import base64,concurrent.futures as cf,contextlib,gzip,hashlib,json,os,re,shutil,stat,subprocess as sp,sys,tempfile,time,traceback
from pathlib import Path
def ok(b,s):
 if not b:raise ValueError(s)
def digest(f):
 with f.open("rb") as q:return hashlib.file_digest(q,"sha256").hexdigest()
def enc(x):return json.dumps(x,separators=(',',':')).encode()
def read(f):return json.loads(f.read_bytes())
def answer(x):
 b=gzip.compress(enc(x),compresslevel=2,mtime=0)
 sys.stdout.buffer.write(str(len(b)).encode()+b'\n'+b);sys.stdout.buffer.flush()
def ip(i):return '127.0.0.'+str(21+i)
def rpcip(i,wan):return ('127.0.2.' if wan else '127.0.0.')+str(21+i)
def exefile(root,name):return root/(name+('.exe' if os.name=='nt' else ''))
NAMES={'app','regulator','native','control'}
ALLOW={'net/config/node_key.json','net/config/genesis.json','net/config/priv_validator_key.json','net/config/config.toml','net/data/priv_validator_state.json',
       'policy.json','rules.json','local/local.json','local/head.json','local/journal.key','lab/plan.json'}
class Node:
 def __init__(self,i,root,bins,files,arm,verbose,cache):
  self.cache=cache
  ok(type(cache)==bool and (not cache or arm=='T'),'cache flag')
  self.i=i;self.root=root/str(i);self.bins=bins;self.arm=arm;self.children={};self.hist=[]
  self.root.mkdir();self.env={k:v for k,v in os.environ.items() if k.upper() in ['PATH','HOME','TMP','TEMP','SYSTEMROOT','WINDIR','COMSPEC','USERPROFILE','TMPDIR','LOCALAPPDATA','PATHEXT']}
  self.env.update(GOMAXPROCS="2",DOCKET_EVENT_HISTORY="1" if verbose else "0")
  if arm=='T':
   self.env.update(DOCKET_RULES=str(self.root/'rules.json'),DOCKET_LOCAL=str(self.root/'local'))
   if 'lab/plan.json' in files:self.env.update(DOCKET_LAB=str(self.root/'lab'))
  for name,b in files.items():
   ok(name in ALLOW,"trial file")
   path=self.root/name;path.parent.mkdir(exist_ok=True,parents=True)
   with path.open('xb') as f:f.write(base64.b64decode(b,validate=True))
  self.log=self.root/'lab/events.ndjson'
 def status(self):
  return {k:v.poll() for k,v in self.children.items()}
 def start(self,which):
  if which=='app':
   prog='control' if self.arm=='P' else 'app'
   args=['--listen','tcp://'+ip(self.i)+':26658']+(['--dir','data'] if self.arm=='P' else ['--state-dir','data','--policy-config','policy.json','--signature-profile']+(['--signature-cache'] if self.cache else []))
  else:
   ok(which=='val','role');prog='regulator' if self.arm=='T' else 'native'
   args=['--home','net','start','--log_level','error']
  ok(which not in self.children,'already started')
  with (self.root/(which+'.log')).open('ab') as log:
   self.children[which]=sp.Popen([exefile(self.bins,prog),*args],stdin=sp.DEVNULL,stdout=log,stderr=log,env=self.env,cwd=self.root,creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
  return which
 def stop(self,strict=True):
  flags=[]
  for name in ('val','app'):
   p=self.children.get(name)
   if strict:ok(p and p.poll() is None,'premature exit '+name)
   if p:
    if p.poll() is None:p.kill()
    p.wait(timeout=15);self.children.pop(name)
    flags.append(p.returncode)
  return flags
 def events(self):
  if not self.log.exists():return []
  return [json.loads(x) for x in self.log.read_bytes().split(b'\n')[:-1] if x]
 def view(self,h):
  x=self.events()
  return dict(hits=sorted(a.stem for a in self.log.parent.glob('*.hit')),status=self.status(),
    latest=max([e["h"] for e in x if e["event"]=="applied"] or [0]),
    signals=[[e['event'],e['r'],e['data'].get("type",0) if isinstance(e["data"],dict) else 0] for e in x if e['h']==h and e['event'] in ('barrier-open','resume-vote','signed','decision','applied','round')])
 def interrupt(self):
  end=self.stop()
  folder=self.root
  pv=read(folder/'net/data/priv_validator_state.json')
  state=read(folder/'data/head.json')
  return dict(exit=end,guard=read(folder/'local/head.json'),head=state,pv={k:pv.get(k) for k in ('height','round','step','signbytes','signature')},
              wal=digest(folder/'net/data/cs.wal/wal'),event_count=len(self.events()))
 def release(self,key):
  ok(key in ['signed-unsent','pair','silent','before-advance','freeze'],'bad gate')
  (self.log.parent/(key+'.release')).write_bytes(b'ok')
 def diagnose(self):
  msgs=[]
  for file in self.root.glob('*.log'):
   tail=file.read_bytes()[-12000:].decode('utf8','replace')
   lines=[x.strip().replace(str(self.root),'<dir>')[:280] for x in tail.splitlines() if any(s in x.lower() for s in ('fatal','panic','mismatch','error','failure','refus','invalid','exited','closed','failed to','err='))]
   msgs+=lines[:3]+lines[-2:]
  return dict(status=self.status(),trail=msgs[:9],events=[[x['event'],x['h'],x['r']] for x in self.events()[-10:]])
 def cmd(self,op,p):
  if op=='start':return self.start(p['which'])
  if op=='view':return self.view(p['h'])
  if op=='release':return self.release(p['key'])
  if op=='interrupt':return self.interrupt()
  if op=='status':return self.status()
  if op=='diagnose':return self.diagnose()
  if op=='result':
   end=self.status()
   self.stop(False)
   h=p['height']
   summary=None
   if self.arm=='T' and h!=999999:
    prefix=('DOCKET_SIGNATURES '+str(h)+' ').encode()
    lines=[json.loads(x[len(prefix):]) for x in (self.root/'app.log').read_bytes().splitlines() if x.startswith(prefix)]
    ok(len(lines)==1 and lines[0]['Capacity']==(32768 if self.cache else 0),'signature telemetry')
    summary=dict(height=h,counters=lines[0])
   return dict(alive=end,signatures=summary,events=[x for x in self.events() if x['h']<=h],
               head=read(self.root/'data/head.json') if self.arm!='P' else None)
  raise ValueError("worker action")
class Worker:
 def __init__(self,root):self.root=root;self.nodes={};self.work=None;self.bins=None
 def close(self):
  for z in self.nodes.values():z.stop(False)
  self.nodes={}
  if self.work:
   self.work.cleanup();self.work=None
 def call(self,p):
  op=p['op']
  if op=='hello':
   self.slot=p['slot'];ok(0<=self.slot<4,'slot')
   remote=not p.get('local')
   if remote:
    ok(sys.platform=='linux','Linux required');self.bins=self.root
   else:self.bins=Path(p['local']).resolve()
   ok(self.bins.is_dir(),'binary folder')
   self.ready={}
   identity=hashlib.sha256((p['tag']+Path('/etc/machine-id').read_text()).encode()).hexdigest() if remote else None
   return dict(os=sys.platform,clock=time.time(),machine=identity,cpu=os.cpu_count())
  if op=='install':
   k=p['name'];ok(k in NAMES and k not in self.ready,'unlisted program')
   path=exefile(self.bins,k)
   if self.bins==self.root:
    with path.open('xb') as f:f.write(gzip.decompress(base64.b64decode(p['bytes'],validate=True)))
    path.chmod(0o700)
   ok(digest(path)==p['sha'],'binary hash')
   self.ready[k]=p['sha']
   return self.ready[k]
  if op=='finish':
   self.close();return True
  if op=='create':
   ok(self.work is None and set(self.ready)==NAMES,'dirty')
   self.work=tempfile.TemporaryDirectory(dir=self.root,prefix='cell-')
   d=Path(self.work.name)
   for i,files in p['files'].items():
    i=int(i);ok(i in range(16) and i%4==self.slot,'mapping')
    self.nodes[i]=Node(i,d,self.bins,files,p['arm'],p['verbose'],p['cache'])
   return {str(i):digest(node.root/'net/config/genesis.json') for i,node in self.nodes.items()}
  ids=p['ids'];ok(len(ids)==len(set(ids)) and set(ids)<=self.nodes.keys(),'targets')
  with cf.ThreadPoolExecutor(len(ids)) as pool:return dict(zip(ids,pool.map(lambda i:self.nodes[i].cmd(op,p),ids)))
def serve():
 if os.name!='nt':os.umask(0o077)
 with tempfile.TemporaryDirectory(prefix='work-') as path:
  obj=Worker(Path(path))
  try:
   stream=sys.stdin.buffer
   while True:
    n=stream.readline()
    if not n:break
    n=int(n);ok(0<n<160<<20,'framed message')
    p=json.loads(stream.read(n))
    if p['op']=='bye':break
    try:answer({'ok':obj.call(p)})
    except Exception as e:answer({'failed':type(e).__name__,'line':traceback.extract_tb(e.__traceback__)[-1].lineno,'summary':str(e)[:160]})
  finally:obj.close()
if __name__=='__main__':serve()

