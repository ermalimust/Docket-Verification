"""Standalone queue experiment. Local only, no SSH, no remote RPC,
and no modification of the measured WAN binaries or sender."""
import sys,shutil,subprocess,os,json,hashlib,tempfile,time,traceback
from pathlib import Path
D=Path(__file__).resolve().parent
P=D.parent
sys.path[:0]=[str(P/'harness'),str(P)]
import fleet
from measure import Run,trial,append,gate,parallel,now
from fleet import Fixture,Fleet,dump,packed,enc,read,b64,un64,digest,exefile,ok
import verify as v

def options(group):
 # n, work mix in the seed batch, repetition. A balanced set of
 # deterministic schedules and order swaps. No arrival after the cut.
 return [(4,'mixed',1),(7,'mixed',1),(4,'mixed',2),(7,'mixed',2),
         (4,'mixed',3),(7,'mixed',3),(4,'sole',1),(7,'sole',1)][group-1]
def choices(group):
 idx=(group-1)//2
 rows=[['work','rr','history','recent'],['rr','recent','work','history'],['recent','history','rr','work'],['rr','work']]
 return rows[idx]
def assignment(n,mix,fix):
 length=2*n-2
 ids=fix.ids
 seed=list(range(length if mix=='mixed' else n-1))
 groups=[[k for k in range(length,len(fix.data))if fix.subjects[k%length]==i][:8]for i in ids]
 return seed,groups
def configure(tree,bins,root):
 # Local-only ABCI wrapper and a single extra input file in the worker.
 app=tree/'code/cometbft_integration'
 dst=root/'bin';dst.mkdir()
 meta=read(bins/'build.json')
 required=read(P/'release.json')['expected'][bins.name]
 ok(meta==required,'tool mismatch')
 for n,h in meta['files'].items():
  ok(digest(bins/n)==h,'tool')
  if n not in ['app','app.exe']:shutil.copyfile(bins/n,dst/n);(dst/n).chmod(0o700)
 qapp=exefile(dst,'app')
 ev=dict(os.environ,CGO_ENABLED='0',GOENV='off',GOTOOLCHAIN='local',GOWORK='off',GOFLAGS='-buildvcs=false',GOAMD64='v1',GOARCH='amd64',GOMAXPROCS='4')
 ev.pop('GOOS',None)
 subprocess.run(['go','build','-mod=readonly','-trimpath','-o',str(qapp),str(D/'queueapp.go')],check=True,cwd=app,env=ev)
 meta['files'][qapp.name]=digest(qapp)
 dump(dst/'build.json',meta)
 src=(P/'harness/role.py').read_text('utf8')
 assert src.count('ALLOW={')==1
 (root/'role.py').write_text(src.replace('ALLOW={',"ALLOW={'queue.json',"),encoding='utf8',newline='\n')
 fleet.D=root
 return dst
class Queues(Fleet):
 def broadcast(self,op,fn=lambda j:{}):
  if op!='create':return super().broadcast(op,fn)
  def inputs(slot):
   doc=fn(slot)
   for i,files in doc['files'].items():
    body=dict(Seed=[b64(self.x.data[k]) for k in self.seed],Local=[b64(self.x.data[k]) for k in self.q[i]])
    files['queue.json']=b64(enc(body))
   return doc
  return super().broadcast(op,inputs)

def collect(run):
 f=run.f;x=run.x
 run.common(41,limit=120)
 blocks=[];p=run.rpc[0];lookup={b64(z):i for i,z in enumerate(x.data)}
 sizes={}
 for low in [1,21]:
  for z in p.request('blockchain',minHeight=str(low),maxHeight=str(low+19))['block_metas']:sizes[int(z['header']['height'])]=int(z['block_size'])
 for i in range(1,41):
  kw={'height':str(i)};ans=p.request('block',**kw);wire=ans['block'];bid=ans['block_id']
  tx=wire['data']['txs'];wire['data']['txs']=[]
  result=p.request('block_results',**kw)
  com=p.request('commit',**kw)['signed_header']['commit']
  ok(bid==com['block_id'] and not result.get('validator_updates')and len(tx)==len(result['txs_results'])and all(t['code']==0 for t in result['txs_results']),'native validity')
  ev=next(m for m in result['finalize_block_events']if m['type']=='docket.period.v2')
  blocks.append(dict(Height=i,Us=-1,Hash=bid['hash'],Author=wire['header']['proposer_address'],Users=[lookup[z]for z in tx[1:-1]],
       Path=tx[0],Marker=tx[-1],Parts=bid['parts'],Wire=wire,Bytes=sizes[i],App=result['app_hash'],Event=ev['attributes'][0]['value'],
       Extra=0,ExtraDigest='',Round=int(com['round']),Signatures=com['signatures']))
 def endpoint(i):
  p=run.rpc[i]
  target=p.request('block',height='21')['block_id']['hash'];end=p.request('block',height='40')['block_id']['hash']
  post=p.request('block_results',height='40')['app_hash'];nextapp=p.request('block',height='41')['block']['header']['app_hash']
  vals=p.request('validators',height='40',per_page='100')['validators']
  return [i,21,target,40,end,post,nextapp,sorted([[v['address'],int(v['voting_power'])] for v in vals])]
 peers=list(parallel(run.m,endpoint).values())
 f.check()
 events=f.call('result',height=40)
 run.meta.update(events=[events[i]['events']for i in run.m])
 return dict(Blocks=blocks,meta=run.meta,Peers=peers,cell=run.c,Seed=f.seed,Queues=f.q)
def lab(run):
 f,x,c=run.f,run.x,run.c
 x.create(run.plans,'T',c['mode'],20,3,True,False)
 run.meta['rules']=x.config
 f.start(run.m)
 run.until(run.mesh,'mesh',60);run.common(6)
 run.meta['mesh']=run.n*(run.n-1)
 run.hold('freeze',run.m);run.release('freeze',run.m)
 return collect(run)
def generate(work,out,stop=8):
 out.mkdir(parents=True,exist_ok=False)
 choose='windows-amd64' if os.name=='nt'else 'linux-amd64'
 with tempfile.TemporaryDirectory(prefix='queue-')as s:
  bins=configure(work/'tree',work/choose,Path(s))
  dump(out/'plan.json',dict(kind='loopback-private-queues',groups=stop,build=read(bins/'build.json'),start=now(),driver=digest(Path(__file__)),adapter=digest(D/'queueapp.go')))
  with Queues(bins)as f:
   for idx in range(1,stop+1):
    n,mode,rep=options(idx)
    with tempfile.TemporaryDirectory(prefix='trials-')as z:
     x=f.x=Fixture(f,Path(z),n,9*(2*n-2),rep)
     f.seed,f.q=assignment(n,mode,x)
     fh=packed(out/f'input-{idx}.json.gz',x.public)
     for j,arm in enumerate(choices(idx),1):
      fn=f'{idx}-{j}-{arm}.json.gz'
      cell=trial(n,mode=arm,rep=rep,tag=arm,rate=0,seconds=0)
      run=Run(x,cell)
      ref=dict(group=idx,n=n,assignment=mode,file=fn,mode=arm,fixture=fh,started=now())
      print(idx,n,mode,arm,now(),flush=True)
      append(out/'started.ndjson',ref)
      try:
       row=lab(run)
       h=packed(out/fn,row)
       ref.update(sha256=h,status='ok')
      except Exception as ex:
       ref.update(status='failed',reason=type(ex).__name__,line=traceback.extract_tb(ex.__traceback__)[-1].lineno)
       print(str(f.call('diagnose'))[:500],flush=True)
       traceback.print_exc(limit=3)
      finally:
       run.cleanup()
       append(out/'runs.ndjson',dict(ref,ended=now()))
      time.sleep(.35)
 print('Queue network collection complete',flush=True)


def audit(work,out):
 bins=work/('windows-amd64'if os.name=='nt'else'linux-amd64')
 manifest=read(out/'plan.json')
 ok(manifest['driver']==digest(Path(__file__))and manifest['adapter']==digest(D/'queueapp.go'),'driver hash')
 started=v.lines(out/'started.ndjson');log=v.lines(out/'runs.ndjson')
 checks=v.program(bins,'blocks',out)
 expected=[(i,name)for i in range(1,manifest['groups']+1)for name in choices(i)]
 ok(len(started)==len(log) and expected==[(t['group'],t['mode'])for t in log],'all attempts retained')
 result=[]
 for a,b in zip(started,log):
  ok(all(b[k]==x for k,x in a.items()),'records')
  if b['status']!='ok':
   result.append({k:b[k]for k in ['group','mode','status','reason','line']})
   continue
  i,fn=b['group'],b['file']
  p=out/f'input-{i}.json.gz';z=out/fn
  ok(digest(p)==b['fixture'] and digest(z)==b['sha256'],'cell identity')
  inp=v.fixture(p);fixture,g,ids,pairs,who=inp;row=v.read(z)
  n,mix,rep=options(i)
  ok(len(ids)==n and mix==b['assignment'] and row['cell']==trial(n,mode=b['mode'],rep=rep,tag=b['mode'],rate=0,seconds=0),'trial')
  T=v.schedule(*inp,row,local_queue=True)
  native=v.native_trace(fixture,g,row,bins)
  ok(len(T)==40,'complete periods')
  seed=list(range(2*n-2 if mix=='mixed'else n-1))
  lists=[[k for k in range(2*n-2,len(who)) if who[k]==author][:8] for author in ids]
  ok(row['Seed']==seed and row['Queues']==lists,'queue allocation')
  count=[0]*n;when=[[]for j in ids];wins=[0]*n
  for t,block in enumerate(row['Blocks'],1):
   j=ids.index(block['Author'])
   if t<=20:wanted=seed if t==1 else []
   else:
    wins[j]+=1
    wanted=lists[j][count[j]:count[j]+1]
    if wanted:count[j]+=1;when[j].append(t-20)
   ok(block['Users']==wanted,'nonlocal admission')
  result.append(dict(group=i,mode=b['mode'],n=n,assignment=mix,status='ok',items=count,wins=wins,when=when,rounds=[t['round']for t in T],
                    weights=T[20]['weights'],votes=native['votes'],proposals=native['envelopes']))
  print(i,b['mode'],n,mix,count,sum(count),max(t['round'] for t in T))
 ok(checks['runs']==sum(x['status']=='ok' for x in result) and checks['blocks']==40*checks['runs'],'native block audit')
 return dict(native=checks,measurements=result)
if __name__=='__main__':
 import argparse
 parser=argparse.ArgumentParser()
 parser.add_argument('work',type=Path);parser.add_argument('out',type=Path)
 parser.add_argument('--collect',action='store_true');parser.add_argument('--groups',type=int,choices=range(1,9),default=8)
 a=parser.parse_args();work=a.work.resolve();out=a.out.resolve()
 if a.collect:generate(work,out,a.groups)
 r=audit(work,out);q=out/'summary.json'
 if a.collect:dump(q,r)
 else:ok(r==read(q),'unexpected results')
 print('Queue verification passed')

