"""Check the dispersion of the earlier local tail estimates. No cloud calls."""
import csv,gzip,hashlib,io,json,statistics,sys
from pathlib import Path
D=Path(__file__).resolve().parent
def require(ok,why):
 if not ok:raise ValueError(why)
def fetch(file,checksum):
 buf=file.read_bytes()
 require(hashlib.sha256(buf).hexdigest()==checksum,'different input')
 return json.loads(gzip.decompress(buf))
def summarize(tag,rep,z,p99,observed):
 users=z['Response'];seen=set()
 require(len(users)==12288,'offered requests')
 a=[]
 for block in z['Blocks']:
  for i in block['Users']or []:
   require(i not in seen and 0<=i<len(users) and 0<=users[i][0]<=block['Us'],'dispatch order')
   seen.add(i)
   a.append((block['Us']-users[i][0],block['Height'],i,block['Round']))
 rank=(99*len(a)+99)//100
 tail,h,_,r=sorted(a)[rank-1]
 require(len(a)==observed and tail==p99,'archived quantile')
 return dict(series=tag,rep=rep,planned=len(users),observed=len(a),rank=rank,p99_us=tail,height=h,round=r,
    in_window_blocks=sum(b['Us']<=24_000_000 for b in z['Blocks']))
def recount():
 f=D.parent.parent/'evidence/final/long';one=json.loads((f/'plan.json').read_bytes())
 two=json.loads((D/'clocks.json').read_bytes())
 require(one['sender']==two['sender']and all(two[k]in one['binary'].values()for k in ('application','engine')),'program identity')
 rows=[]
 for raw in (f/'runs.ndjson').read_bytes().splitlines():
  v=json.loads(raw)
  if v['arm']=='T' and v['rate']==512:
   require(v['status']=='ok' and v['seconds']==24,'eligibility')
   m=v['stats'];a=fetch(f/v['file'],v['sha256'])
   rows.append(summarize('earlier',v['rep'],a,round(1000*m['p99_ms']),m['observed']))
 for v in two['rows']:
  rows.append(summarize('later',v['rep'],fetch(D/v['clock'],v['sha256']),v['rank99_us'],v['observed']))
 rows.sort(key=lambda r:(r['series'],r['rep']))
 for name in ('earlier','later'):
  b=[r for r in rows if r['series']==name]
  require([r['rep']for r in b]==[1,2,3,4],'coverage')
  if sys.argv[1:]!=['--csv']:
   print(name,'median p99 (s)',statistics.median(r['p99_us']for r in b)/1e6,'injection blocks',[r['in_window_blocks']for r in b])
 dest=io.StringIO(newline='')
 w=csv.DictWriter(dest,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
 if sys.argv[1:]==['--csv']:sys.stdout.write(dest.getvalue())
 else:require(dest.getvalue().encode()==(D/'tails.csv').read_bytes(),'different table')
if __name__=='__main__':recount()
