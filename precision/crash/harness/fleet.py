"""Four private validator hosts plus a separate controller/load generator.
Without an inventory, isolated loopback trials only. No cloud provisioning."""
import sys,os,shlex,base64,json,re,ipaddress,contextlib,concurrent.futures as cf,threading,hashlib,tempfile,secrets,tomllib,subprocess as sp,time,shutil,gzip
from pathlib import Path
from role import ok,digest,enc,read,exefile,ip,rpcip,NAMES
D=Path(__file__).resolve().parent
def b64(s):return base64.b64encode(s).decode()
def un64(s):return base64.b64decode(s,validate=True)
def dump(p,x):
 with p.open('xb') as f:f.write(enc(x)+b'\n')
def packed(p,x):
 with p.open('xb') as f:f.write(gzip.compress(enc(x),compresslevel=3,mtime=0))
 return digest(p)
def localcmd():return [sys.executable,'-I','-B','-u']
def parallel(seq,fun):
 seq=list(seq)
 with cf.ThreadPoolExecutor(len(seq)) as t:return dict(zip(seq,t.map(fun,seq)))
ROLES=['v1','v2','v3','v4','loadgen']
def hosts(path):
 if not path:return None
 rows=read(path)['roles'];ok(set(rows)==set(ROLES),'five roles')
 for v,r in zip(ROLES,['beijing','beijing','shanghai','shenzhen','beijing']):
  h=rows[v];ok(h['region']==r and re.fullmatch('[a-zA-Z][a-zA-Z0-9_-]{1,55}',h['ssh']),'inventory')
  a=ipaddress.ip_address(h['ip'])
  ok(a.version==4 and any(a in ipaddress.ip_network(k) for k in ['10.0.0.0/8','172.16.0.0/12','192.168.0.0/16']),'must be private')
 ok(all(len({h[k] for h in rows.values()})==5 for k in ('ip','ssh')),'distinct hosts')
 return [rows[x] for x in ROLES]
def command(aliases,cfg,i):
 bootstrap='import sys;s=sys.stdin.buffer;exec(compile(s.read(int(s.readline())),"<role>","exec"))'
 if not aliases:return localcmd()+['-c',bootstrap]
 args=['ssh','-T','-F',str(cfg),'-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','ForwardAgent=no','-o','ExitOnForwardFailure=yes','-o','ServerAliveInterval=15','-o','Compression=no']
 for j in range(i,16,4):args+=['-L',f'{ip(j)}:26657:{rpcip(j,True)}:26657']
 return args+[aliases[i]['ssh'],'python3 -I -B -u -c '+shlex.quote(bootstrap)]
class Conn:
 def __init__(self,cmd):
  self.p=p=sp.Popen(cmd,stdin=sp.PIPE,stdout=sp.PIPE,creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
  self.lock=threading.Lock()
  self.send((D/'role.py').read_bytes())
 def send(self,data):
  self.p.stdin.write(str(len(data)).encode()+b'\n'+data);self.p.stdin.flush()
 def close(self):
  with contextlib.suppress(Exception):self.send(enc(dict(op='bye')));self.p.stdin.close()
  try:self.p.wait(timeout=20)
  except sp.TimeoutExpired:self.p.kill();self.p.wait(timeout=5)
 def call(self,op,**kw):
  with self.lock:
   self.send(enc(dict(op=op,**kw)))
   z=self.p.stdout.readline()
   ok(z and z.strip().isdigit() and int(z)<(200<<20),'stopped worker')
   result=json.loads(gzip.decompress(self.p.stdout.read(int(z))))
   if 'ok' not in result:raise RuntimeError(str(result))
   return result['ok']
class Fleet:
 def __init__(self,bins,inventory=None,cfg=None):
  self.bins=bins.resolve();self.hosts=hosts(inventory);self.cfg=cfg
  self.env={k:v for k,v in os.environ.items() if k.upper() in ['PATH','HOME','TMP','TEMP','SYSTEMROOT','WINDIR','COMSPEC','USERPROFILE','LOCALAPPDATA','TMPDIR','PATHEXT']}
  self.env.update(GOMAXPROCS="2")
  self.wan=bool(inventory)
  ok(bool(cfg)==self.wan and (not self.wan or (cfg.is_file() and sys.platform=='linux')),'SSH config')
  self.progs=read(self.bins/'build.json')['files']
  for name,h in self.progs.items():
   ok(re.fullmatch('[A-Za-z0-9_-]+(?:.exe)?',name) and digest(self.bins/name)==h,'integrity '+name)
  self.conn={}
 def __enter__(self):
  try:
   tag=secrets.token_hex(20)
   def connect(i):
    self.conn[i]=c=Conn(command(self.hosts,self.cfg,i)); t0=time.time()
    h=c.call('hello',slot=i,local='' if self.wan else str(self.bins),tag=tag)
    ok(t0-3<h.pop('clock')<time.time()+3,'clocks')
    return h
   self.nodes=list(parallel(range(4),connect).values())
   if self.wan:
    names={x['machine'] for x in self.nodes}
    other=hashlib.sha256((tag+Path('/etc/machine-id').read_text()).encode()).hexdigest()
    ok(len(names)==4 and other not in names,'distinct controller and four hosts')
   for x in self.nodes:x.pop('machine')
   for p in sorted(NAMES):
    f=exefile(self.bins,p);h=self.progs[f.name]
    b=b64(gzip.compress(f.read_bytes(),compresslevel=2,mtime=0)) if self.wan else ''
    result=parallel(range(4),lambda i:self.conn[i].call('install',name=p,bytes=b,sha=h))
    ok(set(result.values())=={h},'program transfer check')
   return self
  except BaseException:
   self.__exit__(None,None,None);raise
 def __exit__(self,*_):
  if self.conn:parallel(list(self.conn),lambda i:self.conn[i].close())
 def broadcast(self,op,fn=lambda j:{}):return parallel(range(4),lambda j:self.conn[j].call(op,**fn(j)))
 def call(self,op,ids=None,**kw):
  if ids is None:ids=range(self.n)
  d={}
  for i in ids:d.setdefault(i%4,[]).append(i)
  rows=parallel(d,lambda j:self.conn[j].call(op,ids=d[j],**kw))
  return {int(i):v for r in rows.values() for i,v in r.items()}
 def start(self,ids):
  self.call('start',ids,which='app')
  time.sleep(.38)
  self.call('start',ids,which='val')
 def check(self):
  for i,z in self.call('status').items():ok(i in getattr(self,'down',[]) or all(v is None for v in z.values()),f'child exited {i} {z}')
 def endpoint(self,i):
  addr=self.hosts[i%4]['ip'] if self.wan else '127.93.0.'+str(11+i)
  return addr+':'+str(26656+i//4)
 def run(self,home,prog,*args):
  r=sp.run([exefile(self.bins,prog),*args],env=self.env,cwd=home,stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.PIPE,timeout=180,creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
  ok(r.returncode==0,prog+' failed with '+str(r.returncode)+' '+r.stderr.decode('utf8','replace')[:95])
TIMEOUTS={"timeout_propose":"3s","timeout_propose_delta":"500ms","timeout_prevote":"1s",
 "timeout_prevote_delta":"500ms","timeout_precommit":"1s","timeout_precommit_delta":"500ms",
 "timeout_commit":"100ms","skip_timeout_commit":False}
def config(src,f,i,keys,arm):
 x=src.decode().replace('\r\n','\n').replace('\\\\','/')
 def put(k,val):
  nonlocal x
  x,n=re.subn('(?m)^'+k+r' = .+$',k+' = '+json.dumps(val),x)
  ok(n==1,'setting '+k)
 ips=[f.endpoint(j) for j in range(len(keys))]
 for old,new in [('127.0.0.1:26658',ip(i)+':26658'),('127.0.0.1:26657',rpcip(i,f.wan)+':26657'),('0.0.0.0:26656',ips[i])]:
  ok(x.count('tcp://'+old)==1,'config');x=x.replace('tcp://'+old,'tcp://'+new)
 put('persistent_peers',','.join(keys[j]+'@'+v for j,v in enumerate(ips) if j!=i))
 for k,v in dict(pex=False,addr_book_strict=False,allow_duplicate_ip=True,max_num_outbound_peers=20,max_num_inbound_peers=40,timeout_commit='100ms',moniker='docket-v'+str(i+1),discard_abci_responses=False).items():put(k,v)
 if arm!='T':put('priv_validator_laddr','tcp://'+ip(i)+':26661')
 a=tomllib.loads(x)
 ok(not a['blocksync'].get('adaptive_sync',False),'sequential sync')
 ok(all(a['consensus'][k]==v for k,v in TIMEOUTS.items()),'timeout profile')
 ok('tcp://0.0.0.0:' not in x and not a['rpc']['unsafe'] and a['p2p']['laddr']=='tcp://'+ips[i] and not a['p2p']['seeds'],'private binds')
 return x.encode()
class Fixture:
 def __init__(self,f,home,n,size,rep,profile='mixed'):
  self.h=home;self.f=f;self.n=f.n=n
  f.run(home,'native','--home','cli','testnet','--v',str(n),'--n','0','--o','net','--populate-persistent-peers','--starting-ip-address',ip(0))
  from fixtures import generate
  nodes=[home/f'net/node{i}' for i in range(n)]
  pub=read(nodes[0]/'config/genesis.json')
  vs=pub['validators'];ok(len(vs)==n and all(int(v['power'])==1 for v in vs),'unit voting powers')
  order=sorted(range(n),key=lambda j:vs[j]['address'])
  # Ingress is last in address order. Rotate the slot of rank 2.
  # Ranks 1 and 2 stop at the end of period one. Only rank 1 earns work.
  self.perm=[n-1]+list(range(n-1))
  slot=(rep-1)%3+1
  self.perm[slot],self.perm[2]=self.perm[2],self.perm[slot]
  self.dirs=[nodes[order[j]] for j in self.perm]
  pub['validators']=[vs[order[j]] for j in self.perm]
  self.gen=pub;self.ids=[v['address'] for v in pub['validators']]
  self.keys=[]
  for i,node in enumerate(self.dirs):
   ok(read(node/'config/priv_validator_key.json')['address']==self.ids[i],'validator ordering')
   pubkey=un64(read(node/'config/node_key.json')['priv_key']['value'])[-32:]
   self.keys.append(hashlib.sha256(pubkey).hexdigest()[:40])
  self.subjects=[self.ids[0]]*(n-1)+self.ids[1:]
  if profile=='first':self.subjects=[min(self.ids)]
  if profile=='single':self.subjects=self.ids[:1]
  if profile=='equal':self.subjects=self.ids[:]
  generate(home,self.subjects,size)
  self.data=(home/'p/input.ndjson').read_bytes().splitlines()
  self.policy=read(home/'p/policy-public.json')
  ok(len(self.data)==len(set(self.data))==size,'input cardinality')
  self.public=dict(Genesis=b64(enc(pub)),Inputs=[b64(z) for z in self.data],policy=self.policy,subjects=self.subjects,rep=rep)
  self.rulecache={}
 def rules(self,mode,period,budget):
  key=(mode,period,budget)
  if key in self.rulecache:return self.rulecache[key]
  leaf='seal'+str(len(self.rulecache))
  dump(self.h/(leaf+'.json'),dict(Chain=self.gen['chain_id'],Period=period,Budget=budget,Mode=mode,Nodes=[dict(Address=x,Power='1',Host='') for x in self.ids]))
  self.f.run(self.h,'keys',leaf+'.json',leaf)
  self.rulecache[key]=self.h/leaf
  return self.h/leaf
 def create(self,plan,arm,mode,period,budget,trace,verbose):
  sel=self.rules(mode,period,budget) if arm=='T' else None
  self.config=read(sel/'rules.json') if sel else None
  data={}
  for i,src in enumerate(self.dirs):
   files={'net/'+name:(src/name).read_bytes() for name in ('config/node_key.json','config/priv_validator_key.json','data/priv_validator_state.json')}
   files['net/config/genesis.json']=enc(self.gen)
   files['net/config/config.toml']=config((src/'config/config.toml').read_bytes(),self.f,i,self.keys,arm)
   if arm=='T':files['policy.json']=enc(self.policy)
   if sel:
    for a in ('head.json','journal.key','local.json'):files['local/'+a]=(sel/str(i)/a).read_bytes()
    files['rules.json']=enc(self.config)
    if trace:files['lab/plan.json']=enc(plan[i])
   data[i]={k:b64(v) for k,v in files.items()}
  ans=self.f.broadcast('create',lambda j:dict(arm=arm,verbose=verbose,files={i:v for i,v in data.items() if i%4==j}))
  ok(sum(len(r) for r in ans.values())==self.n and set(v for r in ans.values() for v in r.values())=={hashlib.sha256(enc(self.gen)).hexdigest()},'common genesis')

