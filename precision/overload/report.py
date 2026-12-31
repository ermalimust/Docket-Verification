"""Replay reader clocks from every raw row, preserving blocks of three runs."""
from pathlib import Path
import csv,gzip,hashlib,io,json,math,statistics as st,sys
D=Path(__file__).resolve().parent
sys.path.insert(0,str(D/'harness'))
from design import STAGES
def need(test,msg):
 if not test:raise ValueError(msg)
def jsonb(x):return (json.dumps(x,sort_keys=True,indent=2,allow_nan=False)+'\n').encode()
def load(f):return json.loads(f.read_bytes())
def sheet(rows):
 f=io.StringIO()
 w=csv.DictWriter(f,fieldnames=sorted(rows[0]),lineterminator='\n')
 w.writeheader();w.writerows(rows)
 return f.getvalue().encode()
def p99(xs):
 ys=sorted(xs)
 return None if not ys else round(ys[math.ceil(len(ys)*.99)-1]/1000,3)
def independent(detail):
 # Separate calculation, keyed only by run plan and raw client/ingress clocks.
 protocol=load(D/'protocol.json')
 groups=sorted((D/'records').iterdir(),key=lambda f:int(f.name[4:]))
 need(groups and [f.name for f in groups]==['load'+str(k) for k in STAGES][:len(groups)],'ascending labels')
 need(len(detail)==len(groups)*9,'network count')
 for f in groups:
  order=protocol['order'][f.name]
  need(load(f/'plan.json')['plan']==order and len(order)==3,'triple order')
  files=[json.loads(s) for s in (f/'runs.ndjson').read_text().splitlines()]
  need(len(files)==9,'run count')
  for pos,trio in enumerate(order,1):
   need(sorted(x['tag'] for x in trio)==list('PRW'),'three policies')
   sha=hashlib.sha256((f/f'input-{pos}.json.gz').read_bytes()).hexdigest()
   for j,c in enumerate(trio,1):
    name=f'{pos}-{j}-{c["tag"]}.json.gz'
    item=files[(pos-1)*3+j-1];raw=(f/name).read_bytes()
    need(item['cell']==c and item['file']==name and item['status']=='ok' and item['fixture']==sha and hashlib.sha256(raw).hexdigest()==item['sha256'],'manifest')
    r=json.loads(gzip.decompress(raw));R=r['Response']
    row,=[t for t in detail if t['rep']==c['rep'] and t['arm']==c['tag']]
    need(row['fixture']==sha and row['position']==j and row['rate']==c['rate'] and row['seconds']==c['seconds'] and r['cell']==c,'group assignment')
    rate=c['rate'];dur=c['seconds'];end=dur*10**6;n=rate*dur
    m=row['metrics']
    obs=[(u,b['Us'])for b in r['Blocks']if b['Us']>=0 for u in b['Users']]
    need(len(R)==n and len({i for i,t in obs})==len(obs) and all(0<=R[i][0]<=t for i,t in obs),'unique inclusions')
    lat=[t-R[i][0] for i,t in obs];times=[t-i*10**6//rate for i,t in obs]
    by2=sum(t<=2000000 for t in lat);win=sum(t<=end for _,t in obs)
    got=dict(planned=n,sent=sum(e[0]>=0 for e in R),positive=sum(e[2]==0 for e in R),
      negative=sum(e[2]>0 for e in R),rpc=sum(e[2]==-2 for e in R),transport=sum(e[2]==-1 for e in R),
      unsent=sum(e[2]==-3 for e in R),observed=len(obs),seen_in=win,
      at_end_acknowledged_unseen=sum(code==0 and ack<=end for _,ack,code in R)-sum(R[i][2]==0 and max(t,R[i][1])<=end for i,t in obs),
      acknowledged_unseen=sum(e[2]==0 for e in R)-sum(R[i][2]==0 for i,t in obs),
      lag_ms_99=p99(lat),scheduled_ms_99=p99(times),post2=by2,by_2s=sum(z<=2000000 for z in times),
      over=(20*win<19*n and 20*by2<19*n),throughput=round(win/dur,6),blocks=sum(0<=b['Us']<=end for b in r['Blocks']))
    if dur==96:
     # Recreate counts on a 0.1 s grid by sorting arrivals into bins.
     grid=[0]*961
     for i,t in obs:
      if t<=end:grid[(t+99999)//100000]+=1
     acc=grid[0];points=[]
     for k in range(1,961):
      acc+=grid[k]
      if k>240:points.append(k*rate/10-acc)
     means=[round(st.mean(points[k:k+120]),4) for k in range(0,720,120)]
     slope=sum((k-2.5)*val for k,val in enumerate(means))/210
     def mid(s):
      group=sorted(t-R[i][0]for i,t in obs if s*1000000<=R[i][0]<(s+24)*1000000)
      return round(group[(len(group)-1)//2]/1000,3) if group else None
     first,last=mid(24),mid(72)
     flags=[100*sum(24000000<t<=end for i,t in obs)>=98*72*rate,slope<=rate/72,
            last is not None and first is not None and last<=first+250,100*len(obs)>=99*n]
     got.update(stable=all(flags),criteria=flags,slope=round(slope,6))
    for key,x in got.items():need(m[key]==x,(name,key,m[key],x))
    del r,raw,obs,lat,times
labels=dict(P='Stock',R='RR',W='Work')
def stats(rows):
 planned=sum(t['planned']for t in rows)
 out=dict(trials=len(rows),flags=sum(x['over']for x in rows))
 if 'stable'in rows[0]:
  out.update(passed=sum(t['stable'] for t in rows),criterion_counts=[sum(y)for y in zip(*(x['criteria']for x in rows))])
 for k in ('planned','sent','positive','negative','ambiguous','transport','rpc','unsent','seen_in','by_2s','post2','observed','acknowledged_unseen','at_end_acknowledged_unseen','blocks','verified_height','poll_errors','unequal','nonzero'):
  out[k]=sum(x[k] for x in rows)
  if k not in ('blocks','verified_height','nonzero','poll_errors','unequal'):
   out[k+'_pct']=round(100*out[k]/planned,5)
 for k in ('throughput','lag_ms_99','scheduled_ms_99','late_dispatch_p99_ms','ack_p99_ms','seen_in','by_2s','post2','unsent','slope','rate72'):
  v=[x[k] for x in rows if x.get(k)!=None]
  if v:out[k+'_range']=[min(v),st.median(v),max(v)]
 return out
def show(x):return ('%.1f'%x)
def make(detail,native):
 summary={};pairs=[];rows=[];table=[]
 for rate in sorted({t['rate'] for t in detail}):
  a=[t for t in detail if t['rate']==rate]
  keys=sorted({t['rep'] for t in a});need(len(keys)==3 and len(a)==9,'three groups per offer')
  panel={}
  for k in keys:
   group={t['arm']:t['metrics']for t in a if t['rep']==k}
   need(len(group)==3,'matched triple')
   for x,y in ('WP','WR','RP'):
    p=dict(rate=rate,rep=k,contrast=labels[x]+' minus '+labels[y])
    for u in ('throughput','lag_ms_99','seen_in','by_2s','post2','positive','unsent','blocks'):
     p[u]=round(group[x][u]-group[y][u],6)if None not in (group[x][u],group[y][u]) else None
    pairs.append(p)
  for tag,name in labels.items():
   part=[z for z in a if z['arm']==tag]
   need(sorted(z['position'] for z in part)==[1,2,3] and len(set(z['fixture']for z in part))==3,'order rotation')
   for z in part:
    flat={k:v for k,v in z.items() if k!='metrics'}
    flat.update({k:v for k,v in z['metrics'].items() if not isinstance(v,(list,dict))})
    rows.append(flat)
   s=stats([z['metrics']for z in part]);panel[name]=s
   values=[str(rate) if tag=='P' else '',name,*[show(s[q+'_pct']) for q in ('sent','positive','seen_in','by_2s','post2','observed')],str(s['flags'])]
   table.append(' & '.join(values)+r'\\')
  for z in a:
   m=z['metrics']
   for cutoff in (90,95,97.5):
    need((100*max(m['seen_in'],m['post2'])<cutoff*m['planned'])==m['over'],'cutoff sensitivity')
  summary[rate]=panel
 need(all(x['flags']>=2 for x in summary[max(summary)].values()),'final level')
 for rate in list(summary)[:-1]:
  need(any(x['flags']<2 for x in summary[rate].values()),'stopping rule')
 keys=sorted(set().union(*(set(z)for z in rows)))
 data={'runs.csv':sheet([{k:z.get(k)for k in keys}for z in rows]),'paired.csv':sheet(pairs),
       'summary.json':jsonb(summary),'table-S16.tex':('\n'.join(table)+'\n').encode(),'details.json':jsonb(detail)}
 if native is not None:
  need(len(native)==len(detail)//3 and sum(x['runs'] for x in native)==len(detail) and sum(x['blocks'] for x in native)==sum(t['metrics']['verified_height']for t in detail),'Go coverage')
  data['native.json']=jsonb(native)
 return data
def finish(detail,native,dest):
 independent(detail)
 result=make(detail,native)
 if dest:
  dest.mkdir(exist_ok=False,parents=True)
  for name,b in result.items():(dest/name).write_bytes(b)
 else:
  for name,b in result.items():need((D/'results'/name).read_bytes()==b,'mismatch '+name)
 print('Three regions, matched triples:',len(detail)//3,'networks:',len(detail))
 print('Offer | arm | dispatch, ACK, read, planned+2, dispatch+2, follow-up (%) | crossings')
 print(result['table-S16.tex'].decode())
if __name__=='__main__':
 finish(load(D/'results/details.json'),load(D/'results/native.json'),None)
