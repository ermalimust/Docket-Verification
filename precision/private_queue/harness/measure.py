"""Private FIFO experiment with one external monotonic observer."""
from fleet import *
import argparse,http.client,datetime,statistics,traceback,math,random,collections
from time import perf_counter as mono,sleep
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec='milliseconds')
def append(f,d):
 with f.open('ab',buffering=0) as w:w.write(enc(d)+b'\n');os.fsync(w.fileno())
class RPC:
 def __init__(self,i):
  self.h=ip(i);self.c=None
 def request(self,op,**args):
  ok(op in ('status','block','commit','block_results','validators','net_info','blockchain'),'read-only control')
  for turn in range(2):
   if not self.c:self.c=http.client.HTTPConnection(self.h,26657,timeout=15)
   try:
    self.c.request("POST","/",enc(dict(jsonrpc="2.0",id=1,method=op,params=args)),{'Content-Type':'application/json'})
    x=json.loads(self.c.getresponse().read())
    if 'result' not in x:raise RuntimeError(str(x.get("error",{}))[:120])
    return x['result']
   except (OSError,http.client.HTTPException):
    self.close()
    if turn:raise
 def close(self):
  if self.c:self.c.close()
  self.c=None
 def height(self):
  try:return int(self.request('status')['sync_info']['latest_block_height'])
  except Exception:self.close();return -1
def gate(point,h,r=0,action="pause",key=None):return dict(Point=point,Action=action,ID=key or point,Height=h,Round=r)
def spec(n,kind,perm,ids,h):
 nodes=range(n);a=0;b=perm.index(0);c=perm.index(1);d=perm.index(2) if n>3 else None
 q=2*n//3+1
 out=[[] for _ in nodes]
 order=[a]+[perm.index(r) for r in range(n-1)]
 if kind in ('conflict','split'):
  ok(n==4,'split schedule for 4')
  for x in ('defer-proposal','defer-parts'):out[d].append(gate(x,h,0,'defer'))
  for j in (b,d):out[j].append(gate('defer-prevote-'+ids[a],h,0,'defer'))
  for j in (a,c):out[j].append(gate('signed-unsent',h))
  for j in (a,d):out[j].append(gate('prevote-before-intent',h,1,key='pair'))
 if kind in ('single','joint','held'):
  for j in nodes:out[j].append(gate('signed-unsent',h))
 if kind=='quiet':
  ok(n==7 and h==21,'second period with seven members')
  for j in (b,c):
   for height in range(h,h+20):
    for rr in range(n):
     out[j].append(gate('silent',height,rr,'drop','quiet-%d-%d'%(height,rr)))
 if kind=='skip':
  for j in nodes:out[j].append(gate('silent',h,0,'drop'))
 return out,order
def trial(n=4,case='clean',mode='work',rate=512,seconds=24,period=20,budget=3,arm='T',trace=True,profile='mixed',verbose=False,rep=1,tag=''):
 return dict(n=n,case=case,mode=mode,rate=rate,seconds=seconds,period=period,budget=budget,arm=arm,trace=trace,profile=profile,verbose=verbose,rep=rep,tag=tag)
class Run:
 def __init__(self,x,c):
  self.x=x;self.f=x.f;self.c=c;self.n=c['n'];self.m=range(self.n);self.h=c['period']+1
  self.rpc=[RPC(i) for i in self.m];self.p=None
  self.plans,self.order=spec(self.n,c['case'],x.perm,x.ids,self.h)
  if c['trace']:
   ok(c['arm']=='T' and self.h>7,'traced warmup')
   for plan in self.plans:plan.insert(0,gate('freeze',7))
  self.meta=dict(timeouts=TIMEOUTS,actions=[],cuts={},order=self.order,target=self.h,plan=self.plans)
  self.t0=mono()
 def note(self,action,**kw):
  ts=round((mono()-self.t0)*1e6)
  self.meta['actions'].append(dict(us=ts,action=action,**kw))
  if action not in ('held','release'):print(action,round(ts/1e6,3),flush=True)
 def until(self,query,key,limit=35):
  deadline=mono()+limit;next_check=0
  while True:
   z=query()
   if z:return z
   if mono()>deadline:raise TimeoutError(key)
   if mono()>next_check:self.f.check();next_check=mono()+1.
   sleep(.055)
 def heights(self,ids=None):return parallel(self.m if ids is None else ids,lambda j:self.rpc[j].height())
 def common(self,h,ids=None,limit=60):
  def tryread():
   z=self.heights(ids)
   return z if min(z.values())>=h else None
  return self.until(tryread,'common height '+str(h),limit)
 def mesh(self):
  def match(i):
   try:return sorted(x['node_info']['id'] for x in self.rpc[i].request('net_info')['peers'])
   except Exception:self.rpc[i].close();return []
  matrix=parallel(self.m,match)
  return all(matrix[i]==sorted(x for j,x in enumerate(self.x.keys) if i!=j) for i in self.m)
 def run(self):
  self.x.create(self.plans,self.c['arm'],self.c['mode'],20,3,False,False)
  self.meta['rules']=self.x.config
  self.f.start(self.m)
  self.until(self.mesh,'mesh',60)
  self.common(5)
  self.meta['mesh']=12
  # One observer clock. Record every request interval, including repeated
  # observations, from well before the release through the second period.
  self.times={i:-1 for i in range(1,61)}
  polls=self.meta['polls']=[]
  base=time.monotonic_ns()
  def us():return (time.monotonic_ns()-base)//1000
  high=0
  while high<60:
   start=us()
   ok(start<90_000_000,'observer deadline')
   st=self.rpc[0].request('status')['sync_info']
   end=us()
   h=int(st['latest_block_height'])
   ok(h>=high and (high or h<20),'observer coverage')
   polls.append([start,end,h,st['latest_block_hash'] if h>high else ''])
   for k in range(max(20,high+1),min(60,h)+1):self.times[k]=end
   high=h
   if high<60:sleep(.010)
  return collect(self)
 def cleanup(self):
  if self.p and self.p.poll() is None:self.p.kill();self.p.wait(timeout=10)
  for r in self.rpc:r.close()
  self.f.broadcast('finish')
  p=self.x.h/'send.json'
  if p.is_file():p.unlink()
  (self.x.h/'send.json.launch').unlink(missing_ok=True)


def collect(run):
 f=run.f;x=run.x
 run.common(61,limit=120)
 blocks=[];p=run.rpc[0];lookup={b64(z):i for i,z in enumerate(x.data)}
 sizes={}
 for low in [1,21,41]:
  for z in p.request('blockchain',minHeight=str(low),maxHeight=str(low+19))['block_metas']:sizes[int(z['header']['height'])]=int(z['block_size'])
 for i in range(1,61):
  kw={'height':str(i)};ans=p.request('block',**kw);wire=ans['block'];bid=ans['block_id']
  tx=wire['data']['txs'] or [];wire['data']['txs']=[]
  result=p.request('block_results',**kw)
  com=p.request('commit',**kw)['signed_header']['commit']
  ok(bid==com['block_id'] and not result.get('validator_updates')and len(tx)==len(result['txs_results'] or [])and all(t['code']==0 for t in result['txs_results'] or []),'native validity')
  policy=run.c['arm']=='T'
  ev=next(m for m in result['finalize_block_events']if m['type']=='docket.period.v3') if policy else None
  blocks.append(dict(Height=i,Us=run.times[i],Hash=bid['hash'],Author=wire['header']['proposer_address'],Users=[lookup[z]for z in (tx[1:-1] if policy else tx)],
       Path=tx[0] if policy else '',Marker=tx[-1] if policy else '',Parts=bid['parts'],Wire=wire,Bytes=sizes[i],App=result['app_hash'],Event=ev['attributes'][0]['value'] if policy else '',
       Extra=0,ExtraDigest='',Round=int(com['round']),Signatures=com['signatures']))
 def endpoint(i):
  p=run.rpc[i]
  target=p.request('block',height='21')['block_id']['hash'];end=p.request('block',height='60')['block_id']['hash']
  post=p.request('block_results',height='60')['app_hash'];nextapp=p.request('block',height='61')['block']['header']['app_hash']
  vals=p.request('validators',height='60',per_page='100')['validators']
  return [i,21,target,60,end,post,nextapp,sorted([[v['address'],int(v['voting_power'])] for v in vals])]
 peers=list(parallel(run.m,endpoint).values())
 f.check()
 return dict(Blocks=blocks,meta=run.meta,Peers=peers,cell=run.c,Seed=f.seed,Queues=f.q)

def suite(bins,inventory,cfg,out,jobs,label):
 ok(not out.exists() and 'onedrive' not in str(out.resolve()).lower(),'new local result directory')
 ok(os.name=='nt' or (os.umask(0o077)>=0),'private')
 out.mkdir(parents=True)
 doc=dict(timeouts=TIMEOUTS,suite=label,mode='five-host-ssh' if inventory else 'loopback',plan=jobs,binaries=read(bins/'build.json'),start=now(),
          drivers={f.name:digest(f) for f in [D/'role.py',D/'fleet.py',D/'measure.py',D/'design.py',D/'fixtures.py'] if f.is_file()},
          rule='one recorded attempt per planned arm; keep incomplete attempts')
 dump(out/'plan.json',doc)
 with Queues(bins,inventory,cfg) as f:
  dump(out/'deployment.json',dict(workers=f.nodes,mode=doc['mode'],validated=True))
  done=0;good=0
  for group,cells in enumerate(jobs,1):
   ok(len({(x['rep'],x['n'],x['profile']) for x in cells})==1,'fixture assignment')
   n=cells[0]['n'];rep=cells[0]['rep']
   with tempfile.TemporaryDirectory(prefix='period-') as folder:
    home=Path(folder)
    size=54
    print('group',group,'create',n,size,now(),flush=True)
    fix=Fixture(f,home,n,size,rep,cells[0]['profile'])
    f.x=fix
    f.seed=list(range(6))
    f.q=[[k for k in range(6,size) if fix.subjects[k%6]==addr][:8] for addr in fix.ids]
    src=packed(out/f'input-{group}.json.gz',fix.public)
    for k,c in enumerate(cells,1):
     name=f'{group}-{k}-{c["tag"] or c["case"]}.json.gz'
     entry=dict(index=done+1,group=group,cell=c,file=name,fixture=src,began=now())
     append(out/'started.ndjson',entry)
     print(done+1,c['tag'],c['case'],now(),flush=True)
     r=Run(fix,c)
     try:
      z=r.run()
      fh=packed(out/name,z)
      a=z['Blocks'][c['period']] if len(z['Blocks'])>c['period'] else None
      rec=dict(status='ok',sha256=fh,blocks=len(z['Blocks']),observed=sum(len(v['Users']) for v in z['Blocks'] if v['Us']>=0),target_round=None if not a else a['Round'])
      good+=1
      print('completed',rec['blocks'],rec['observed'],'target',rec['target_round'],flush=True)
     except Exception as e:
      rec=dict(status='failed',reason=type(e).__name__,line=traceback.extract_tb(e.__traceback__)[-1].lineno)
      print('failure',str(e)[:230],flush=True)
      traceback.print_exc(limit=4)
      with contextlib.suppress(Exception):
       crash=f.call('diagnose')
       print('diagnostics',str(crash)[:1800],flush=True)
       obs=f.call('result',height=999999)
       part=home/'send.json'
       pw=dict(meta=r.meta,events=[obs[j]['events'] for j in range(n)],alive=[obs[j]['alive'] for j in range(n)],raw=read(part) if part.exists() else None)
       rec['partial']=packed(out/('partial-'+name),pw)
     finally:r.cleanup()
     done+=1;append(out/'runs.ndjson',dict(**entry,**rec,finished=now()))
     sleep(.45)
  verified=dict(suite=label,mode=doc['mode'],cells=done,captured=good,failed=done-good)
  dump(out/'verified.json',verified);print(verified,flush=True)
if __name__=='__main__':
 p=argparse.ArgumentParser()
 p.add_argument('bins',type=Path);p.add_argument('output',type=Path);p.add_argument('--inventory',type=Path);p.add_argument('--cfg',type=Path)
 p.add_argument('--label',required=True)
 a=p.parse_args()
 from design import jobs
 suite(a.bins.resolve(),a.inventory,a.cfg,a.output.resolve(),jobs(a.label),a.label)

