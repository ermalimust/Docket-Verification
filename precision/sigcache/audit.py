"""Independent pass over compressed records for timing and per-replica accounting."""
from pathlib import Path
from collections import Counter
from statistics import median
import gzip,json,hashlib,math,csv
R=Path(__file__).resolve().parent
def file(p):return json.loads((R/p).read_bytes())
def require(v,msg):
 if not v:raise ValueError(msg)
def read(p):
 with gzip.open(p)as f:return json.load(f)
def sha(p):
 with p.open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
def verify():
 rec=R/'records'
 m=file('tables/detail.json')
 plans=file('protocol.json')
 rows={(z['rate'],z['rep'],z['arm']):z for z in m}
 require(len(m)==len(rows)==36,'all trials')
 hist={}
 pin=file('records.json')
 require(set(pin)==set(plans['order'])==set(t.name for t in rec.iterdir()),'stages')
 keys=set()
 for lab,groups in plans['order'].items():
  d=rec/lab
  require(pin[lab]=={f.name:sha(f)for f in d.iterdir()},'raw digests')
  for i,grp in enumerate(groups,1):
   u=d/f'input-{i}.json.gz'
   q=read(u)
   keys.add(q['policy']['public_key_base64'])
   for j,c in enumerate(grp,1):
    a=c['tag'];rate=c['rate'];n=rate*c['seconds']
    origin=d/f'{i}-{j}-{a}.json.gz'
    z=read(origin)
    t=rows[(rate,c['rep'],a)]
    require(z['cell']==c and t['fixture']==sha(u) and t['position']==j and t['seconds']==c['seconds'],'trial')
    result=t['metrics'];r=z['Response']
    require(len(r)==len(q['signatures'])==n,'N')
    cut=c['seconds']*1000000
    clock={}
    for block in z['Blocks']:
     if z['First']<block['Height']<=z['LastSeen']:
      for v in block['Users']:
       require(v not in clock and block['Us']>=r[v][0]>=0,'read')
       clock[v]=block['Us']
    lag=sorted(x-r[k][0]for k,x in clock.items())
    plan=sorted(x-(1000000*k)//rate for k,x in clock.items())
    q99=(99*len(clock)-1)//100
    def timely(v):return sum(y<=2000000 for y in v)
    stat=dict(planned=n,sent=sum(v[0]>=0 for v in r),positive=sum(v[2]==0 for v in r),observed=len(clock),seen_in=sum(v<=cut for v in clock.values()),by_2s=timely(plan),post2=timely(lag),lag_ms_99=lag[q99]/1000,scheduled_ms_99=plan[q99]/1000,verified_height=len(z['Blocks']))
    require(all(result[k]==v for k,v in stat.items()),'timing')
    require(result['over']==(min(n-stat['seen_in'],n-stat['post2'])*20>n),'stress')
    if t['telemetry']:
     require([s['counters'] for s in z['meta']['signatures']]==t['telemetry'],'counters')
     for index,counters in enumerate(t['telemetry']):
      nfinal=sum(len(y['Users'])for y in z['Blocks'])
      require(counters['Final']['Calls']==nfinal,'commit cross-check')
      for stage in ('Check','Prepare','Process','Final'):
       x=counters[stage]
       require(0<=x['Hits']<=x['Calls'] and x['Invalid']==0,'counts')
       hist.setdefault(a+'_'+stage,Counter()).update(x)
    else:require(a=='P' and not any(z['meta']['signatures']),'Stock')
 require(len(keys)==12,'distinct issuer keys')
 for k,h in hist.items():
  print(k,h['Calls'],h['Hits'],h['Calls']-h['Hits'])
 print('All 36 timing rows agree with the raw clocks. Twelve distinct issuers.')
if __name__=='__main__':verify()
