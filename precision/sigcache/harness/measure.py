"""Regional and loopback measurements. Timed sender is a separate process.
A run uses only new ephemeral keys. No retry of transactions or measured runs."""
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
 def hold(self,key,ids):
  def seen():
   views=self.f.call('view',ids,h=self.h)
   return all(key in v['hits'] for v in views.values())
  self.until(seen,'gate '+key,55)
  self.note('held',gate=key,who=list(ids))
 def release(self,key,ids):
  self.f.call('release',ids,key=key);self.note('release',gate=key,who=list(ids))
 def interrupt(self,ids):
  self.note('request-stop',who=list(ids))
  data=self.f.call('interrupt',ids)
  self.meta['cuts'].update(data)
  self.note('stopped',who=list(ids))
  for j in ids:self.rpc[j].close()
 def start(self,ids):
  self.note('app-start-request',who=list(ids));self.f.start(ids)
  self.note('val-start-ack',who=list(ids))
 def resume(self,ids):
  def gates():
   views=self.f.call('view',ids,h=self.h)
   return all(['barrier-open',0,0] in z['signals'] and ['resume-vote',0,0] in z['signals'] for z in views.values())
  self.until(gates,'lock recovery',35)
  self.note('resume-seen',who=list(ids))
 def mesh(self):
  def match(i):
   try:return sorted(x['node_info']['id'] for x in self.rpc[i].request('net_info')['peers'])
   except Exception:self.rpc[i].close();return []
  matrix=parallel(self.m,match)
  return all(matrix[i]==sorted(x for j,x in enumerate(self.x.keys) if i!=j) for i in self.m)
 def fault(self,case):
  f=self.f;h=self.h;order=self.order
  a,b,c,d=order[:4];q=self.n*2//3+1;live=order[:q];absent=order[q:]
  if case not in ('single','split','conflict','held','joint'):return
  # All gates are external scheduling only. A "hit" is created by the
  # executable after a real non-nil signed precommit, before publication.
  key='signed-unsent'
  waitfor=[a,c] if case in ('split','conflict') else list(self.m)
  self.hold(key,waitfor)
  ok(self.p.poll() is None,'sender no longer running')
  if case in ('single','conflict'):
   self.interrupt([c]);sleep(2.0)
   self.start([c]);self.resume([c])
  elif case=='joint':
   self.interrupt(absent);self.interrupt(live)
   self.note('all-down',q=live,absent=absent);sleep(2.0)
   self.start(live);self.resume(live)
  else:
   self.note('hold-start');sleep(2.0)
  if case in ('joint','held'):
   if case=='held':self.release(key,live)
   group=self.common(h,live,48)
   self.note('q-ahead',heights=group)
   if case=='joint':self.start(absent)
   else:self.release(key,absent)
  else:
   self.release(key,waitfor)
   if case in ('split','conflict'):
    self.hold('pair',[a,d])
    def both():
     return all(['signed',1,1] in z['signals'] for z in f.call('view',[b,c],h=h).values())
    self.until(both,'round-1 prevotes',28)
    self.note('observed-votes',who=[b,c]);self.release('pair',[a,d])
  self.note('target-all',heights=self.common(h,limit=70))
 def collect(self,sender):
  c=self.c;arm=c['arm'];stop=sender['Blocks'][-1]['Height'];first=sender['First'];saw={u['Height']:u for u in sender['Blocks']}
  ok(first>=6 and stop>first and sorted(saw)==list(range(first+1,stop+1)),'read continuity')
  if c['case'] in ('single','joint','conflict','held','split','skip'):stop=max(stop,self.h+5)
  if c['case']=='quiet':stop=max(stop,40)
  self.common(stop+1,limit=150 if c['case']=='quiet' else 80)
  client=self.rpc[0]
  inputs={b64(raw):j for j,raw in enumerate(self.x.data)}
  blocks=[];extra=[]
  # The sender never retries a submission. All following queries are reads
  # after its window and follow-up have closed.
  sizes={}
  for lo in range(1,stop+1,20):
   for z in client.request('blockchain',minHeight=str(lo),maxHeight=str(min(stop,lo+19)))['block_metas']:
    sizes[int(z['header']['height'])]=int(z['block_size'])
  for i in range(1,stop+1):
   kw={'height':str(i)}
   ref=client.request('block',**kw);b=ref['block'];bid=ref['block_id'];head=b['header']
   current=client.request('block_results',**kw)
   tx=b['data']['txs'] or []
   ok(int(head['height'])==i and current['height']==str(i) and len(current.get('txs_results') or [])==len(tx)
       and all(v['code']==0 for v in current.get('txs_results') or []) and not current.get('validator_updates'),'execution')
   b['data']['txs']=[]
   path=tx[0] if arm=='T' else '';marker=tx[-1] if arm!='P' else ''
   users=[inputs[x] for x in tx[int(arm=='T'):len(tx)-int(arm!='P')]]
   commit=client.request('commit',**kw)['signed_header']['commit']
   ok(commit['block_id']==bid and int(commit['height'])==i,'commit mismatch')
   events={v['type']:v['attributes'][0]['value'] for v in current.get('finalize_block_events') or [] if v['type'].startswith('docket.')}
   value=events.get('docket.period.v3','')
   ok(bool(value)==(arm!='P'),'event coverage')
   large=events.get('docket.history.diagnostic','')
   ok(bool(large)==c['verbose'],'history mode')
   us=saw[i]['Us'] if i in saw else -1
   z=dict(Height=i,Us=us,Hash=bid['hash'],Author=head['proposer_address'],Users=users,Path=path,Marker=marker)
   if i in saw:ok(z==saw[i],'sender block snapshot')
   z.update(Parts=bid['parts'],Wire=b,Bytes=sizes[i],App=current['app_hash'],Event=value,Extra=len(large),
            ExtraDigest=hashlib.sha256(large.encode()).hexdigest() if large else '',Round=int(commit['round']),Signatures=commit['signatures'])
   blocks.append(z)
  def checkpeer(j):
   p=self.rpc[j];last=str(stop)
   tip=p.request('block',height=last)['block_id']
   votes=p.request('validators',height=last,per_page='100')['validators']
   authority=sorted([[v['address'],int(v['voting_power'])] for v in votes])
   app=p.request('block_results',height=last)['app_hash']
   nxt=p.request('block',height=str(stop+1))['block']['header']['app_hash']
   h=self.h if self.h<=stop else stop
   targeted=p.request('block',height=str(h))['block_id']
   ok(tip['hash']==blocks[-1]['Hash'] and app==blocks[-1]['App'] and nxt==un64(app).hex().upper()
     and targeted['hash']==blocks[h-1]['Hash'] and authority==sorted([[v,1]for v in self.x.ids]),'target, endpoint or authority mismatch')
   return [j,h,targeted['hash'],stop,tip['hash'],app,nxt,authority]
  peers=list(parallel(self.m,checkpeer).values())
  sender['LastSeen']=max(saw);sender['Blocks']=blocks
  sender['Peers']=peers
  return sender
 def run(self):
  c=self.c;f=self.f;x=self.x
  x.create(self.plans,c['arm'],c['mode'],c['period'],c['budget'],c['trace'],c['verbose'],c['tag']=='C')
  self.meta['rules']=x.config
  f.start(self.m)
  self.until(self.mesh,'full mesh',45);self.common(6,limit=70);f.check()
  self.meta['mesh']=self.n*(self.n-1)
  if c['trace']:self.hold('freeze',self.m)
  path=x.h/'send.json' 
  ok(not path.exists(),'new output')
  self.t0=mono();self.meta['launcher_us']=time.time_ns()//1000
  self.p=sp.Popen([exefile(f.bins,'sender'),x.h/'p/input.ndjson',c['arm'],str(c['rate']),str(c['seconds']),path],stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.PIPE,env=dict(f.env,DOCKET_SYNC_WARMUP=str(int(c['trace']))),cwd=x.h,creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
  self.note('sender-launch')
  if c['trace']:
   when=x.h/'send.json.launch'
   def confirm():
    ok(self.p.poll() is None,'sender did not reach warmup')
    return when.exists() and when.stat().st_size>=16
   self.until(confirm,'sender readiness',12)
   self.meta['sync_us']=int(when.read_bytes())
   when.unlink()
   while self.meta['sync_us']>time.time_ns()//1000+35000:sleep(.002)
   self.release('freeze',self.m)
  self.fault(c['case'])
  self.p.wait(timeout=c['seconds']+80)
  ok(self.p.returncode==0,'client '+str(self.p.returncode)+' '+self.p.stderr.read(200).decode('utf-8','replace'))
  self.note('sender-done');self.meta['done_us']=time.time_ns()//1000
  s=read(path);self.raw=s.copy()
  self.meta['snapshot']=hashlib.sha256(enc(s)).hexdigest()
  row=self.collect(s)
  f.check()
  self.until(self.mesh,'end mesh',50)
  z=f.call('result',height=len(row['Blocks']))
  ok(all(res['alive']=={'val':None,'app':None} for res in z.values()),'incomplete processes')
  self.meta['events']=[z[j]['events'] for j in self.m]
  self.meta['signatures']=[z[j]['signatures'] for j in self.m]
  self.meta['heads']=[z[j]['head'] for j in self.m]
  return dict(**row,meta=self.meta,cell=c,RawStart=0)
 def cleanup(self):
  if self.p and self.p.poll() is None:self.p.kill();self.p.wait(timeout=10)
  for r in self.rpc:r.close()
  self.f.broadcast('finish')
  p=self.x.h/'send.json'
  if p.is_file():p.unlink()
  (self.x.h/'send.json.launch').unlink(missing_ok=True)


def suite(bins,inventory,cfg,out,jobs,label):
 ok(not out.exists() and 'onedrive' not in str(out.resolve()).lower(),'new local result directory')
 ok(os.name=='nt' or (os.umask(0o077)>=0),'private')
 out.mkdir(parents=True)
 doc=dict(timeouts=TIMEOUTS,suite=label,mode='five-host-ssh' if inventory else 'loopback',plan=jobs,binaries=read(bins/'build.json'),start=now(),
          drivers={f.name:digest(f) for f in [D/'role.py',D/'fleet.py',D/'measure.py',D/'design.py',D/'fixtures.py'] if f.is_file()},
          rule='one recorded attempt per planned arm; keep incomplete attempts')
 dump(out/'plan.json',doc)
 with Fleet(bins,inventory,cfg) as f:
  dump(out/'deployment.json',dict(workers=f.nodes,mode=doc['mode'],validated=True))
  done=0;good=0
  for group,cells in enumerate(jobs,1):
   ok(len({(x['rep'],x['n'],x['profile']) for x in cells})==1,'fixture assignment')
   n=cells[0]['n'];rep=cells[0]['rep']
   with tempfile.TemporaryDirectory(prefix='period-') as folder:
    home=Path(folder)
    size=max(c['rate']*c['seconds'] for c in cells)
    print('group',group,'create',n,size,now(),flush=True)
    fix=Fixture(f,home,n,size,rep,cells[0]['profile'])
    # Only the signatures vary across otherwise deterministic synthetic jobs.
    # Pin the full encoded fixture and keep all signatures for offline expansion.
    slim=fix.public.copy()
    slim['full_sha256']=hashlib.sha256(enc(fix.public)).hexdigest()
    slim['signatures']=[json.loads(t)['signature'] for t in fix.data]
    del slim['Inputs']
    src=packed(out/f'input-{group}.json.gz',slim)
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

