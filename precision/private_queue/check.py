"""Recount the three-region private FIFO trials. Python >=3.11 and cryptography."""
from pathlib import Path
from statistics import mean,median
import argparse,csv,sys,json,hashlib,os,collections
D=Path(__file__).resolve().parent
sys.path[:0]=[str(D/'harness'),str(D.parent)]
from design import layout,jobs
from verify import check,read,lines,schedule,program
from fixture_check import fixture
from fleet import TIMEOUTS
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def clock(row):
 # The endpoint is the status response at the fixed ingress; no clocks
 # from validators are subtracted. Bracket server visibility using the
 # preceding negative poll's START and the first positive poll's END.
 ps=row['meta']['polls'];b=row['Blocks'];last=0;prev=None;end0=0
 brackets={}
 for begin,end,h,digest in ps:
  check(0<=end0<=begin<=end and last<=h<=60,'monotone status timeline')
  check(digest==(b[h-1]['Hash'] if h>last else ''),'observer hash')
  for i in range(max(20,last+1),h+1):
   check(prev is not None and b[i-1]['Us']==end,'first positive poll')
   brackets[i]=(prev,end)
  prev=begin;end0=end;last=h
 check(ps[0][2]<20 and last==60 and len(brackets)==41,'complete timeline')
 return brackets
def inspect(inp,r,rep):
 x,g,ids,pairs,subjects=inp
 t=schedule(*inp,r,local_queue=True)
 check(len(t)==60 and r['meta']['timeouts']==TIMEOUTS,'trial extent')
 host,rank,_=layout(rep); tag=r['cell']['tag']
 groups=[[i for i in range(6,54) if subjects[i]==id_][:8] for id_ in ids]
 check(r['Seed']==list(range(6)) and groups==r['Queues'],'fixtures')
 b=r['Blocks'];queues=[[] for _ in ids]
 check(b[0]['Users']==r['Seed'] and all(not v['Users'] for v in b[1:20]),'warmup')
 check(x['subjects'][0]==ids[host] and sorted(ids)[rank]==ids[host],'recipient')
 if tag!='P':
  weights=[16]*4
  if tag=='W':
   weights=[24]*4;weights[rank]=40
  check(all(s['weights']==weights for s in t[20:40]),'weights after seed')
 clocks=clock(r);l0,r0=clocks[20]
 for h,v in enumerate(b[20:],21):
  k=ids.index(v['Author']);n=len(queues[k])
  check(v['Users']==groups[k][n:n+1],'head of owner FIFO')
  if n<8:queues[k].append(h)
 rows=[]
 for k,q in enumerate(queues):
  for i,job in enumerate(groups[k]):
   h=q[i] if len(q)>i else None
   l,u=clocks[h or 60]
   rows.append(dict(rep=rep,arm=tag,worker=int(k==host),slot=k+1,rank=sorted(ids).index(ids[k])+1,position=i+1,input=job,
     height=h,observed_us=u-r0 if h else None,low_us=l-r0,high_us=u-l0,censored=int(h is None)))
 return rows,dict(max_width_us=max(u-l for l,u in clocks.values()),polls=len(r['meta']['polls']),later_rounds=sum(z['Round']>0 for z in b))
def campaign(root,bins=None,local=False):
 pr=read(D/'protocol.json');tasks=[];details=[];seen=set()
 for k in pr['source']:check(sha(D/k)==pr['source'][k],'source '+k)
 for name,digest in pr['components'].items():
  if not name.startswith('bin/'):check(sha(D/'harness'/name)==digest,'driver '+name)
 for label in (['pilot'] if local else ['fifo1','fifo2','fifo3']):
  d=root if local else root/label
  p=read(d/'plan.json');start=lines(d/'started.ndjson');finish=lines(d/'runs.ndjson')
  design=jobs('fifo1')[:1] if local else jobs(label)
  check(p['plan']==design and p['suite']==label and p['timeouts']==TIMEOUTS,'plan')
  check(len(start)==len(finish)==3*len(design),'attempts')
  for k,v in p['drivers'].items():check(sha(D/'harness'/k)==v,'code')
  mode='five-host-ssh' if not local else 'loopback'
  if not local:
   check(design==pr['order'][label] and p['binaries']==pr['binaries']['linux'],'frozen campaign')
   check(read(d/'deployment.json')==dict(workers=[dict(os='linux',cpu=4)]*4,mode=mode,validated=True),'deployment')
  check(p['mode']==mode and read(d/'verified.json')==dict(suite=label,mode=mode,cells=len(finish),captured=len(finish),failed=0),'all attempted arms')
  for group,arms in enumerate(design,1):
   rep=arms[0]['rep'];f=d/f'input-{group}.json.gz';inp=fixture(f)
   check(not seen.intersection(inp[2]) and len(set(inp[2]))==4,'fresh members');seen.update(inp[2])
   for i,c in enumerate(arms,1):
    pos=(group-1)*3+i-1; rec=finish[pos]
    key=f"{group}-{i}-{c['tag']}.json.gz"
    a=dict(index=pos+1,group=group,cell=c,file=key,fixture=sha(f),began=rec['began'])
    check(start[pos]==a and rec['status']=='ok' and rec['sha256']==sha(d/key) and all(rec[k]==v for k,v in a.items()),'index')
    data=read(d/key);check(data['cell']==c,'arm')
    rows,summary=inspect(inp,data,rep)
    check(rec['blocks']==60 and rec['observed']==sum(not x['censored'] for x in rows),'counters')
    tasks.extend(rows);details.append(dict(rep=rep,arm=c['tag'],**summary))
  if bins:
   counts=program(bins,'blocks',d)
   check(counts['runs']==len(finish) and counts['blocks']==60*len(finish) and counts['commit_signatures']>=180*len(finish),'native replay')
   print(label,counts)
 return tasks,details

def summarize(tasks):
 check(len(tasks)>0 and not sum(x['censored'] for x in tasks),'incomplete queues, do not report complete-case means')
 out=[];n=len(tasks)//96
 for rep in range(1,n+1):
  for arm in 'WPR':
   t=[x for x in tasks if x['rep']==rep and x['arm']==arm]
   check(len(t)==32,'count')
   u=dict(rep=rep,arm=arm,rank=layout(rep)[1]+1,host=layout(rep)[0]+1)
   for key,worker in [('fav',1),('peer',0),('all',None)]:
    a=[x for x in t if worker is None or x['worker']==worker]
    for m in ['mean','last']:
     rows=a if m=='mean' else [x for x in a if x['position']==8]
     for suffix,field in [('', 'observed_us'),('_lo','low_us'),('_hi','high_us')]:
      u[key+'_'+m+suffix]=mean(x[field] for x in rows)/1e6
    u[key+'_served20']=sum(x['height']<=40 for x in a)
   u['makespan']=max(x['observed_us'] for x in t)/1e6
   out.append(u)
 results={}
 for k in ['fav_mean','fav_last','peer_mean','peer_last','all_mean','makespan']:
  z={i:[x[k] for x in out if x['arm']==i] for i in 'WPR'}
  a=results[k]=dict(medians={i:median(w) for i,w in z.items()})
  left=[x for x in out if x['arm']=='W']
  for i in 'PR':
   right=[x for x in out if x['arm']==i]
   ds=[x[k]-y[k] for x,y in zip(left,right)]
   a[i]=dict(delta=median(ds),faster=sum(d<0 for d in ds),slower=sum(d>0 for d in ds),range=[min(ds),max(ds)])
   if k!='makespan':
    lo=[x[k+'_lo']-y[k+'_hi'] for x,y in zip(left,right)]
    hi=[x[k+'_hi']-y[k+'_lo'] for x,y in zip(left,right)]
    a[i].update(bracket=[median(lo),median(hi)],clear_faster=sum(h<0 for h in hi),clear_slower=sum(l>0 for l in lo))
 return out,results
def write_csv(path,rows):
 with path.open('w',encoding='utf8',newline='')as f:
  w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
def table(stats):
 # First three numbers are marginal medians. Last two are paired
 # differences, computed before taking a median. Direction counts
 # describe Work faster (worker) or slower (peers).
 lines=[]
 for key,title in [('fav_mean','Worker, task'),('fav_last','Worker, last'),('peer_mean','Peers, task'),('peer_last','Peers, last'),('all_mean','All, task'),('makespan','All, last')]:
  a=stats[key]
  cells=[title]+[f"{a['medians'][i]:.2f}" for i in 'WPR']
  for i in 'PR':
   sign='+' if a[i]['delta']>=0 else '-'
   cells.append('$'+sign+f"{abs(a[i]['delta']):.2f}"+'$')
  lines.append(' & '.join(cells)+r'\\')
 return '\n'.join(lines)+'\n'
def main():
 p=argparse.ArgumentParser()
 p.add_argument('--build',type=Path,help='rebuild.py output, for native CometBFT checks')
 p.add_argument('--out',type=Path,help='new directory for tables and individual task times')
 p.add_argument('--pilot',type=Path,help='a separately recorded loopback pilot')
 args=p.parse_args()
 bins=args.build.resolve()/('windows-amd64' if os.name=='nt' else 'linux-amd64') if args.build else None
 if bins:
  wanted=read(D.parent/'release.json')['expected'][bins.name]['files']
  name='blocks.exe' if os.name=='nt' else 'blocks'
  check(sha(bins/name)==wanted[name],'native checker digest')
 if not args.pilot:
  from carousel import echo_rtt
  cal=read(D/'rtt.json')
  check(cal['program']==sha(Path(echo_rtt.__file__)),'echo calibration')
  links=echo_rtt.summarize(cal)
  inter=[x['median_ms']for x in links if set([x['source'],x['destination']])!={1,2}]
  check(len(inter)==10,'cross-region links')
  print('Inter-region directional median RTT range (ms)',min(inter),max(inter))
 tasks,d=campaign(args.pilot or D/'data',bins,bool(args.pilot))
 print('networks, blocks, tasks, censored',len(d),60*len(d),len(tasks),sum(t['censored'] for t in tasks))
 print('later rounds, max observation width (us)',sum(t['later_rounds'] for t in d),max(t['max_width_us'] for t in d))
 if args.out:
  args.out.mkdir(parents=True,exist_ok=False)
  write_csv(args.out/'tasks.csv',tasks);write_csv(args.out/'observer.csv',d)
 rows,stats=summarize(tasks)
 for tag in 'WPR':
  arm=[x for x in rows if x['arm']==tag]
  def group(z):return [y for y in tasks if y['rep']==z['rep'] and y['arm']==tag]
  first=[z['fav_served20'] for z in arm]
  last=[max(y['height'] for y in group(z) if y['worker']) for z in arm]
  stop=[max(y['height'] for y in group(z)) for z in arm]
  print(tag,'first 20 worker counts',sorted(set(first)),'finish heights',sorted(last),'last job',sorted(set(stop)),'unused slots through last job',sorted({x-20-32 for x in stop}))
 text=table(stats)
 if not args.pilot and (D/'results/table-S15.tex').exists():
  check(text==(D/'results/table-S15.tex').read_text(encoding='ascii') and stats==read(D/'results/results.json'),'published summary')
 print(text,end='')
 if args.out:
  (args.out/'table-S15.tex').write_text(text,encoding='ascii',newline='\n')
  write_csv(args.out/'runs.csv',rows)
  (args.out/'results.json').write_text(json.dumps(stats,indent=2)+'\n',encoding='utf8',newline='\n')
 for k,z in stats.items():
  print(k,'Work, Stock, RR (s)',*(round(x,4) for x in z['medians'].values()),'paired Work minus Stock, RR (s)',*(round(z[i]['delta'],4) for i in 'PR'),'faster trials',*(z[i]['faster'] for i in 'PR'))
 if not bins:print('Application and observer replay only. Supply --build for native block and vote verification.')
if __name__=='__main__':main()
