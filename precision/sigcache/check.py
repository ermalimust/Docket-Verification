"""Rebuild fixtures and independently replay the three-arm load staircase."""
import argparse,collections,concurrent.futures,gzip,hashlib,json,os,shutil,sys,tempfile
from pathlib import Path
D=Path(__file__).resolve().parent
sys.path[:0]=[str(D/'harness'),str(D)]
import design,fixtures,verify as v,metrics
from verify import check,digest,read,enc,lines
from measure import TIMEOUTS
PHASES=('Check','Prepare','Process','Final')
def telemetry(row):
 ss=row['meta']['signatures']
 tag=row['cell']['tag']
 if tag=='P':
  check(ss==[None]*4,'Stock recorded claims');return []
 check(len(ss)==4 and tag in ('C','W'),'missing validator telemetry')
 n=sum(len(b['Users']) for b in row['Blocks'])
 cap=32768 if tag=='C' else 0
 checks=[]
 for i,s in enumerate(ss):
  d=s['counters']
  check(s['height']==len(row['Blocks']) and d['Capacity']==cap,'common committed prefix or wrong treatment')
  check(set(d)==set(PHASES)|{'Capacity','Evictions','Entries'},'shape')
  check(d['Final']['Calls']==n,'each validator checks every finalized work item')
  inserted=0
  for k in PHASES:
   f=d[k]
   check(set(f)=={'Calls','Hits','Invalid','Bypass','Nanos'} and all(type(x)==int and x>=0 for x in f.values()),'counter shape')
   check(f['Hits']+f['Invalid']<=f['Calls'] and not f['Invalid'],'signature validity')
   check(f['Bypass']==(0 if cap else f['Calls']) and (cap or not f['Hits']),'cache flags')
   inserted+=f['Calls']-f['Hits']-f['Bypass']
  check(d['Entries']==min(cap,inserted) and d['Entries']+d['Evictions']==inserted,'FIFO conservation')
  checks.append(d)
 return checks


def expand(compact,p):
 c=read(compact)
 check(set(c)==set('Genesis policy subjects rep full_sha256 signatures'.split()),'fixture members')
 a=dict(Genesis=c['Genesis'],Inputs=[],policy=c['policy'],subjects=c['subjects'],rep=c['rep'])
 policy=a['policy'];subjects=a['subjects']
 for i,sig in enumerate(c['signatures']):
  item=fixtures.task(i)
  obj=v.sha(b'accuchain-artifact-commitment-v1\0'+enc(dict(domain=policy['replay_domain'],policy_id=policy['policy_id'],task=item)))
  tx=dict(schema='accuchain-artifact-work-claim-1',subject=subjects[i%len(subjects)],policy_id=policy['policy_id'],
          replay_domain=policy['replay_domain'],task=item,amount=2,source_height=1,expiry_height=1000000,nonce='run-%09d'%i,commitment=obj,signature=sig)
  a['Inputs'].append(v.B(enc(tx)))
 data=enc(a)
 check(hashlib.sha256(data).hexdigest()==c['full_sha256'],'expanded signed fixture')
 with gzip.open(p,'wb',compresslevel=1) as f:f.write(data)
def replay(src,i,bins):
 plan=read(src/'plan.json')
 starts=lines(src/'started.ndjson');ends=lines(src/'runs.ndjson')
 trio=plan['plan'][i-1]
 compact=src/f'input-{i}.json.gz'
 h=digest(compact)
 details=[]
 with tempfile.TemporaryDirectory() as work:
  folder=Path(work)
  inp=folder/compact.name
  expand(compact,inp)
  prepared=v.fixture(inp)
  a,g,ids,_,_=prepared
  check(a['subjects']==ids[:1]*3+ids[1:] and a['rep']==trio[0]['rep'],'matched workload')
  check(len(a['Inputs'])==trio[0]['rate']*trio[0]['seconds'],'size')
  for j,c in enumerate(trio,1):
   n=(i-1)*3+j
   s,t=starts[n-1],ends[n-1]
   name=f'{i}-{j}-{c["tag"]}.json.gz'
   check(s['index']==n and s['group']==i and s['cell']==c and s['file']==name and s['fixture']==h,'paired manifest')
   check(all(t[k]==x for k,x in s.items()) and t['status']=='ok' and t['sha256']==digest(src/name),'receipt')
   row=read(src/name)
   check(row['cell']==c and row['meta']['timeouts']==plan['timeouts']==TIMEOUTS,'treatment')
   seen=v.sender(a,row)
   tr=v.schedule(*prepared,row)
   check(len(seen)==t['observed'] and len(tr)==t['blocks'],'stored counts')
   m=metrics.stats(row,ids,seen,tr,False)
   sent=row['Response']
   post=sum(t-sent[k][0]<=2000000 for k,t in seen.items())
   k=m['planned']
   check(m['by_2s']<=post<=m['observed']<=m['sent'] and m['sent']==m['positive']+m['negative']+m['ambiguous'],'partition')
   m.update(post2=post,over=max(post,m['seen_in'])*100<95*k,dispatch_late2=sum(z[0]-idx*1000000//c['rate']>2000000 for idx,z in enumerate(sent)))
   details.append(dict(rate=c['rate'],seconds=c['seconds'],arm=c['tag'],rep=c['rep'],position=j,fixture=h,metrics=m,telemetry=telemetry(row)))
   if bins:shutil.copyfile(src/name,folder/name)
  del tr,seen,prepared,a,row,sent
  native=None
  if bins:
   native=v.program(bins,'blocks',folder)
   check(native['runs']==3 and native['blocks']==sum(x['metrics']['verified_height'] for x in details),'signed replay extent')
 print(src.name,i,'matched and replayed',flush=True)
 return details,native
def manifest(src,protocol):
 label=src.name
 p=read(src/'plan.json')
 check(p['suite']==label and design.jobs(label)==p['plan']==protocol['order'][label],'frozen design')
 check(p['binaries']==protocol['binaries']['linux'],'frozen binaries')
 check(p['drivers']=={f.name:digest(f) for f in (D/'harness').glob('*.py')} and all(h==protocol['components'][f] for f,h in p['drivers'].items()),'drivers')
 mode='five-host-ssh'
 dep=read(src/'deployment.json')
 check(dep['mode']==mode and dep['validated'] and p['mode']==mode and len(dep['workers'])==4,'deployment')
 check(read(src/'verified.json')==dict(suite=label,mode=mode,cells=9,captured=9,failed=0),'denominator')
 check(len(lines(src/'started.ndjson'))==len(lines(src/'runs.ndjson'))==9,'receipts')
 files={'plan.json','deployment.json','verified.json','started.ndjson','runs.ndjson'}
 for i,trio in enumerate(p['plan'],1):
  files.add(f'input-{i}.json.gz')
  for j,c in enumerate(trio,1):files.add(f'{i}-{j}-{c["tag"]}.json.gz')
 check(files=={f.name for f in src.iterdir()},'record members')
def entry():
 ap=argparse.ArgumentParser(description=__doc__)
 ap.add_argument('--bin',type=Path,help='precision build platform directory for native replay')
 ap.add_argument('--workers',type=int,default=1)
 ap.add_argument('--write',type=Path,help='write reconstructed results to a separate directory')
 args=ap.parse_args()
 if args.bin:
  b=args.bin/('blocks.exe' if os.name=='nt' else 'blocks')
  check(digest(b)==read(D/'base.json')['blocks'][args.bin.name],'native checker digest')
 protocol=read(D/'protocol.json')
 check(digest(D/'protocol.json')=='9a083429ae8a15c09f9666f73c9b1a6b2ee861de32fb91e19fcdf74ddbc41eaa','pre-run protocol')
 pinned=read(D/'records.json')
 check(set(pinned)==set(protocol['order']),'complete stages')
 for stage,hashes in pinned.items():
  check(hashes=={f.name:digest(f) for f in (D/'records'/stage).iterdir()},'evidence digest')
 for f in (D/'overlay').rglob('*.go'):
  check(digest(f)==protocol['source'][f.relative_to(D/'overlay').as_posix()],'source')
 check(args.workers>=1,'positive worker count')
 folders=sorted((D/'records').iterdir(),key=lambda p:int(p.name[4:]))
 check(folders and [f.name for f in folders]==['load'+str(k) for k in design.STAGES][:len(folders)],'ascending offers')
 for f in folders:
  manifest(f,protocol)
  if f!=folders[-1]:check(not all(design.diagnostic(f)['over'].values()),'stage after stop')
 with concurrent.futures.ProcessPoolExecutor(max_workers=args.workers) as pool:
  jobs=[pool.submit(replay,f,i,args.bin) for f in folders for i in range(1,4)]
  pairs=[z.result() for z in jobs]
 detail=[x for part,_ in pairs for x in part]
 import report
 report.finish(detail,[z for _,z in pairs] if args.bin else None,args.write)
if __name__=='__main__':entry()
