"""Descriptive matched triples. All percentages use scheduled request counts except where noted."""
import csv,json,statistics,sys
from pathlib import Path
from collections import defaultdict
from statistics import median
D=Path(__file__).resolve().parent
PHASES=('Check','Prepare','Process','Final')
def require(x,msg):
 if not x:raise ValueError(msg)
def ratio(x,y):
 return x/y if y else None
def change(x,y):
 return (x/y-1)*100 if y else None
def write_csv(p,rows):
 keys=list(dict.fromkeys(k for row in rows for k in row))
 with p.open('w',encoding='utf-8',newline='')as f:
  w=csv.DictWriter(f,fieldnames=keys);w.writeheader()
  for row in rows:w.writerow({k:round(v,8) if type(v)==float else v for k,v in row.items()})
def reduce(data):
 trials=[];byvalidator=[];trios=defaultdict(dict);byarm=defaultdict(list)
 for row in data:
  d={k:row[k] for k in ('rate','seconds','rep','position','arm')}
  m=row['metrics'];s=row['telemetry']
  n=m['planned'];dur=row['seconds']
  require(n==dur*row['rate'] and m['observed']<=m['sent']<=n,'bad denominator')
  details={k:m[k]for k in ('planned','sent','positive','unsent','seen_in','post2','by_2s','observed','unseen','acknowledged_unseen','verified_height','blocks','unequal','nonzero','users_per_block','late_dispatch_p99_ms','lag_ms_50','lag_ms_99','scheduled_ms_99','over','poll_errors')}
  details.update(read_s=m['seen_in']/dur,read_pct=100*m['seen_in']/n,post_pct=100*m['post2']/n,plan_pct=100*m['by_2s']/n,follow_pct=100*m['observed']/n,blocks_s=m['blocks']/dur,pass96=m.get('stable'),rate72=m.get('rate72'),slope=m.get('slope'),first24=m.get('first24'),last24=m.get('last24'))
  if s:
   require(len(s)==4 and row['arm']!='P','profile')
   for i,c in enumerate(s):
    for stage in PHASES:
     f=c[stage]
     byvalidator.append({**d,'validator':i+1,'stage':stage,'last_height':m['verified_height'],**f,'actual':f['Calls']-f['Hits'],'entries_total':c['Entries'],'evictions_total':c['Evictions']})
   totals={k:sum(c[g][k] for c in s for g in PHASES) for k in ('Calls','Hits','Invalid','Bypass','Nanos')}
   committed=sum(c['Final']['Calls']for c in s)
   checks=totals['Calls']-totals['Hits']
   require(committed>=4*m['observed'] and committed%4==0 and committed>0,'committed checks')
   details.update(totals,actual=checks,hit_pct=100*totals['Hits']/totals['Calls'],finalized_items=committed//4,checks_per_replica_item=checks/committed,us_per_replica_item=totals['Nanos']/1000/committed,evictions=sum(c['Evictions']for c in s))
  else:require(row['arm']=='P','missing counters')
  item=d|details
  key=row['rate'],row['rep']
  require(d['arm']not in trios[key],'duplicate')
  trios[key][d['arm']]=item
  byarm[(row['rate'],d['arm'])].append(item)
  trials.append(item)
 pairs=[]
 for (rate,rep),grp in sorted(trios.items()):
  p,w,c=[grp[k]for k in 'PWC']
  require(len({row['position']for row in grp.values()})==3 and len({row['planned']for row in grp.values()})==1,'unbalanced')
  diff=dict(rate=rate,rep=rep,order=''.join(x['arm']for x in sorted(grp.values(),key=lambda x:x['position'])))
  for k in ('read_s','read_pct','post_pct','plan_pct','follow_pct','blocks_s','lag_ms_99','scheduled_ms_99'):
   diff['C_minus_W_'+k]=c[k]-w[k]
  diff.update(read_gain_pct=change(c['read_s'],w['read_s']),lag99_saving_pct=-change(c['lag_ms_99'],w['lag_ms_99']),checks_saving_pct=-change(c['checks_per_replica_item'],w['checks_per_replica_item']),predicate_time_saving_pct=-change(c['us_per_replica_item'],w['us_per_replica_item']),C_vs_P_read_pct=change(c['read_s'],p['read_s']))
  pairs.append(diff)
 levels=[];diffs=[]
 for (rate,arm),rows in sorted(byarm.items()):
  def med(k):return median(row[k]for row in rows) if all(row.get(k)!=None for row in rows)else None
  fields='read_s read_pct post_pct plan_pct follow_pct blocks_s lag_ms_99 scheduled_ms_99 hit_pct checks_per_replica_item us_per_replica_item'.split()
  levels.append(dict(rate=rate,arm=arm,n=len(rows),seconds=rows[0]['seconds'],stressed=sum(int(x['over']) for x in rows),pass96=sum(int(x['pass96']) for x in rows) if rows[0]['pass96']!=None else None,**{'median_'+k:med(k)for k in fields}))
 for rate in sorted(set(x['rate'] for x in pairs)):
  rows=[s for s in pairs if s['rate']==rate]
  for k in pairs[0]:
   if k in ('rate','rep','order'):continue
   vals=[row[k]for row in rows]
   diffs.append(dict(rate=rate,metric=k,minimum=min(vals),median=median(vals),maximum=max(vals),positive=sum(x>0 for x in vals),negative=sum(x<0 for x in vals)))
 return dict(trials=trials,validators=byvalidator,matched=pairs,levels=levels,paired_ranges=diffs)
def finish(data,native,out):
 tables=reduce(data)
 total=dict(trials=len(data),trios=len(tables['matched']),requests=sum(r['planned']for r in tables['trials']),unique_signed_inputs=sum(r['planned']for r in tables['trials'] if r['arm']=='W'),verified_blocks=sum(r['verified_height'] for r in tables['trials']))
 if native:
  require(sum(x['blocks'] for x in native)==total['verified_blocks'],'Go replay')
  total['commit_signatures']=sum(x['commit_signatures']for x in native)
 print(total)
 if out:
  out.mkdir(parents=True,exist_ok=False)
  for name,rows in tables.items():write_csv(out/(name+'.csv'),rows)
  (out/'summary.json').write_text(json.dumps(total,indent=2)+'\n',encoding='utf8')
  (out/'detail.json').write_text(json.dumps(data,separators=(',',':'))+'\n',encoding='utf8')
 return tables
if __name__=='__main__':
 data=json.loads((D/'tables/detail.json').read_bytes())
 import tempfile
 with tempfile.TemporaryDirectory()as tmp:
  out=Path(tmp)/'again'
  t=finish(data,None,out)
  for name in t:
   k=name+'.csv'
   require((out/k).read_bytes()==(D/'tables'/k).read_bytes(),k)
  print('Matched all five result tables.')
  print((out/'levels.csv').read_text())

