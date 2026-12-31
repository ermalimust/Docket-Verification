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
def trial(n=4,case='clean',mode='work',rate=512,seconds=24,period=20,budget=3,arm='T',trace=True,profile='mixed',verbose=False,rep=1,tag=''):
 return dict(n=n,case=case,mode=mode,rate=rate,seconds=seconds,period=period,budget=budget,arm=arm,trace=trace,profile=profile,verbose=verbose,rep=rep,tag=tag)
class Run:
 def __init__(self,x,c):
  self.x=x;self.f=x.f;self.c=c;self.n=c['n'];self.m=range(self.n);self.h=c['period']+1
  self.rpc=[RPC(i) for i in self.m];self.p=None
  ok(self.n==7 and self.h==21 and c['case']=='crash' and c['trace'],'scope')
  self.dead=[x.perm.index(i) for i in (0,1)]
  self.live=[i for i in self.m if i not in self.dead]
  ok(0 in self.live,'live ingress')
  self.meta=dict(timeouts=TIMEOUTS,actions=[],cuts={},dead=self.dead,live=self.live,target=self.h)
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
 def mesh(self):
  def match(i):
   try:return sorted(x['node_info']['id'] for x in self.rpc[i].request('net_info')['peers'])
   except Exception:self.rpc[i].close();return []
  matrix=parallel(self.m,match)
  return all(matrix[i]==sorted(x for j,x in enumerate(self.x.keys) if i!=j) for i in self.m)
 def collect(self,sender):
  c=self.c;arm='P' if c['arm']=='C' else c['arm'];stop=sender['Blocks'][-1]['Height'];first=sender['First'];saw={u['Height']:u for u in sender['Blocks']}
  ok(first>=6 and stop>first and sorted(saw)==list(range(first+1,stop+1)),'read continuity')
  stop=max(stop,40)
  self.common(stop+1,self.live,limit=150)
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
  peers=list(parallel(self.live,checkpeer).values())
  sender['LastSeen']=max(saw);sender['Blocks']=blocks
  sender['Peers']=peers
  return sender
 def run(self):
  c=self.c;f=self.f;x=self.x
  f.down=[]
  warmup=[[dict(Point='freeze',Action='pause',ID='freeze',Height=7,Round=0)]for _ in self.m]
  x.create(warmup,c['arm'],c['mode'],c['period'],c['budget'],c['trace'],c['verbose'])
  self.meta['rules']=x.config
  f.start(self.m)
  if c['arm']=='T':self.hold('freeze',self.m)
  else:
   self.until(lambda:any('freeze' in v['hits'] for v in self.f.call('view',h=7).values()),'signer barrier',70)
  f.check()
  armed=f.call('arm',self.dead,wan=f.wan)
  ok(all(armed.values()),'armed two')
  path=x.h/'send.json' 
  ok(not path.exists(),'new output')
  self.t0=mono();self.meta['launcher_us']=time.time_ns()//1000
  self.p=sp.Popen([exefile(f.bins,'sender'),x.h/'p/input.ndjson','P' if c['arm']=='C' else c['arm'],str(c['rate']),str(c['seconds']),path],stdin=sp.DEVNULL,stdout=sp.DEVNULL,stderr=sp.PIPE,env=dict(f.env,DOCKET_SYNC_WARMUP=str(int(c['trace']))),cwd=x.h,creationflags=getattr(sp,'CREATE_NO_WINDOW',0))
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
  f.down=self.dead
  self.meta['mesh']=self.n*(self.n-1) if self.mesh() else None
  def stopped():
   a=f.call('cut',self.dead)
   return a if all(v for v in a.values()) else None
  cut=self.until(stopped,'two stops',125)
  self.meta['cuts']=cut
  self.note('both-down')
  print('stops',[(i,b.get('height'),b.get('pvHeight'),b.get('exit'),b.get('error')) for i,b in cut.items()],flush=True)
  self.p.wait(timeout=c['seconds']+80)
  ok(self.p.returncode==0,'client '+str(self.p.returncode)+' '+self.p.stderr.read(200).decode('utf-8','replace'))
  self.note('sender-done');self.meta['done_us']=time.time_ns()//1000
  s=read(path);self.raw=s.copy()
  self.meta['snapshot']=hashlib.sha256(enc(s)).hexdigest()
  row=self.collect(s)
  z=f.call('result',height=len(row['Blocks']))
  self.meta['processes']=[z[j]['alive'] for j in self.m]
  parts=('val','app') if c['arm']=='T' else ('val','app','signer')
  ok(all(z[i]['alive']==dict.fromkeys(parts) for i in self.live),'live through follow-up')
  for i in self.dead:
   v=cut[i]
   ok(v['height']==20 and v['pvHeight']<=20 and v['block']==row['Blocks'][19]['Hash'],'bad cutoff')
   ok(v['exit']==[z[i]['alive'][p] for p in parts] and all(v['exit']),'not down throughout')
  ok(row['First']<20 and row['Blocks'][19]['Us']>=0,'pre-crash injection')
  for b in row['Blocks'][20:]:
   ok(b['Author'] in [x.ids[i] for i in self.live],'dead proposer')
   ok({s['validator_address'] for s in b['Signatures'] if s['block_id_flag']==2}=={x.ids[i]for i in self.live},'five live commits')
  self.meta['events']=[z[j]['events'] for j in self.m]
  self.meta['views']=[z[j]['views'] for j in self.m]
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

