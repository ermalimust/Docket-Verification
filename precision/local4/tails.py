"""Read the public two-crash records under precision/crash/data."""
from pathlib import Path
import gzip,json,sys
from collections import Counter
def evaluate(base):
 results={}
 for name,rate,expected,seconds in [('low3',128,495,4.42),('high3',512,1565,3.62),('high2',512,460,1.46)]:
  x=json.loads(gzip.decompress(next((base/'data'/name).glob('*-carousel.json.gz')).read_bytes()))
  R=x['Response'];B=x['Blocks'];m=x['meta']
  assert len(R)==rate*144 and all(z['height']==20 for z in m['cuts'].values())
  obs={};lat=[];miss=Counter()
  for b in B:
   for i in b['Users']:
    h=b['Height'];t=b['Us'];assert 0<=i<len(R) and i not in obs and t>=R[i][0]
    obs[i]=h;lat.append((t-R[i][0],h))
    if t>i*1000000//rate+2000000:miss[h]+=1
  assert len(obs)==len(R) and sum(miss.values())==expected
  p99=sorted(lat)[(99*len(lat)+99)//100-1]
  assert round(p99[0]/1e6,2)==seconds
  extra=[(b['Height'],b['Round'],b['Us']-B[b['Height']-2]['Us'])for b in B if b['Round']]
  assert not any(b['Round'] for b in B[20:40])
  results[name]=dict(late_by_height=dict(miss),p99_us_height=p99,extra_h_round_gap_us=extra,post20_late=sum(v for k,v in miss.items() if k>20),choices={h:[z['leader']for member in m['views'] for z in member if z['h']==h and z['r']==0]for h,r,g in extra})
 return results
if __name__=='__main__':print(json.dumps(evaluate(Path(sys.argv[1])),indent=1))
