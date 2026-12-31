"""Ascending offers for four equal-power validators. W=Work, P=Stock, R=RR."""
import json,gzip
from pathlib import Path
STAGES={1024:96,1536:96,2048:32,4096:32,8192:16,16384:12}
def jobs(label):
 from measure import trial
 rate=int(label.removeprefix('load'))
 if label!='load'+str(rate):raise ValueError('unexpected label')
 duration=STAGES[rate]
 level=list(STAGES).index(rate)
 order='WPR' if level%2==0 else 'RPW'
 def cell(rep,a):
  return trial(4,'clean',mode='rr' if a=='R' else 'work',rate=rate,seconds=duration,period=20,budget=3,arm='P' if a=='P' else 'T',trace=False,rep=3*level+rep,tag=a)
 return [[cell(i+1,a) for a in order[i:]+order[:i]] for i in range(3)]
def diagnostic(p):
 # Conservative operational trigger, not a test for a particular bottleneck.
 # Post-dispatch and planned-clock deadlines have the same scheduled denominator.
 def one(path):
  with gzip.open(path)as f:r=json.load(f)
  c=r['cell'];rate=c['rate'];limit=c['seconds']*1000000
  res=r['Response'];n=len(res)
  obs={i:b['Us']for b in r['Blocks']for i in b['Users'] if b['Us']>=0}
  by2=sum(t-res[i][0]<=2000000 for i,t in obs.items())
  byplan=sum(t-(i*1000000//rate)<=2000000 for i,t in obs.items())
  end=sum(t<=limit for t in obs.values())
  return [c['rep'],c['tag'],n,sum(z[0]>=0 for z in res),sum(z[2]==0 for z in res),end,by2,byplan,len(obs),int(100*by2<95*n and 100*end<95*n)]
 rows=[one(p/z['file']) for z in map(json.loads,(p/'runs.ndjson').read_text().splitlines()) if z['status']=='ok']
 if len(rows)!=9:raise ValueError('incomplete')
 return dict(rows=rows,over={k:sum(x[-1] for x in rows if x[1]==k)>=2 for k in 'WPR'})
if __name__=='__main__':
 import sys
 print(json.dumps(diagnostic(Path(sys.argv[1]))))

