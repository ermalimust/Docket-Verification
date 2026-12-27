"""Post hoc attribution by containing block. Report associations only.
No fitted latency model. One descriptive sample per fresh network."""
from pathlib import Path
import argparse,collections,csv,gzip,json,statistics as st
R=Path(__file__).resolve().parent
def check(x,n):
 if not x:raise ValueError(n)
def j(p):
 return json.loads(gzip.decompress(p.read_bytes()) if p.suffix=='.gz'else p.read_bytes())
def summary(v):return [len(v),min(v),st.median(v),max(v),sum(v)]
def percentile(v,k):return sorted(v)[(len(v)*k+99)//100-1]
def one(d,row):
 z=j(d/row['run'])
 c=z['cell'];case=c['case'];rate=c['rate']
 blocks=z['Blocks']
 times={i:t for t in blocks if t['Us']>=0 for i in t['Users']}
 check(len(times)==sum(len(t['Users'])for t in blocks if t['Us']>=0),'unique request')
 begin,end=(blocks[19]['Us'],blocks[39]['Us']) if case=='quiet'else (0,c['seconds']*10**6)
 observed=[(t['Us']-z['Response'][i][0],i,t['Height'],t['Round'])for i,t in times.items()if begin*rate<=i*10**6<end*rate]
 check(observed and all(v[0]>=0 for v in observed),'dispatch-to-read')
 p99=percentile([v[0]for v in observed],99)
 tail=[v for v in observed if v[0]>=p99]
 heights=collections.Counter(v[2]for v in tail)
 worst=[h for h,_ in heights.most_common()]
 byround=collections.Counter(v[3] for v in tail)
 def gap(h):
  u,v=blocks[h-2],blocks[h-1]
  check(h>=2 and u['Height']==h-1 and v['Height']==h,'adjacent blocks')
  if u['Us']<0:return None
  return v['Us']-u['Us']
 # Split the elapsed time at the previous ingress read. Neither part is
 # a measurement of time in the mempool or in consensus alone.
 def split_delay(sample):
  totals=collections.Counter()
  for dt,i,h,_ in sample:
   totals['count']+=1
   d=gap(h)
   if d is None:
    totals['missing_previous']+=1
    continue
   check(d>=0,'monotone block-read clock')
   before=max(0,blocks[h-2]['Us']-z['Response'][i][0])
   after=dt-before
   check(before==max(0,dt-d) and 0<=after<=d,'time split')
   totals['earlier_us']+=before
   totals['last_us']+=after
   totals['total_us']+=dt
   totals['earlier_positive']+=int(before>0)
  check(totals['total_us']==totals['earlier_us']+totals['last_us'],'split sum')
  return {k:totals[k] for k in ('count','missing_previous','earlier_us','last_us','total_us','earlier_positive')}
 def describe(h):
  b=blocks[h-1]
  result=dict(height=h,round=b['Round'],users=len(b['Users']),gap_us=gap(h),tail=heights[h])
  if z['meta'].get('events'):
   events=z['meta']['events']
   for kind,tag in [(1,'pv'),(2,'pc')]:
    votes=[e['data']for es in events for e in es if e['h']==h and e['r']==0 and e['event']=='signed' and e['data']['type']==kind]
    distinct={q['validator_address']:q['block_id'] for q in votes}
    check(all(distinct[q['validator_address']]==q['block_id']for q in votes),'same-round addresses')
    vals=collections.Counter(json.dumps(v,sort_keys=True) if v['hash'] else ''for v in distinct.values())
    result[tag]=dict(nil=vals.pop('',0),nonempty=sorted(vals.values()))
  return result
 result=dict(group=row['group'],index=row['index'],arm=c['tag']or case,rate=rate,
             window='omissions'if case=='quiet'else 'injection',reads=len(observed),p99_us=p99,at_or_above=len(tail),
             by_round={str(k):v for k,v in sorted(byround.items())},by_height=[describe(h) for h in worst],time_split=dict(all=split_delay(observed),tail=split_delay(tail)))
 if case in ('conflict','split'):
  check(c['n']==4 and c['period']==20,'split configuration')
  roles=z['meta']['order']
  check(sorted(roles)==[0,1,2,3] and roles[0]==0,'beneficiary and three sorted members')
  named={}
  for u,events in enumerate(z['meta']['events']):
   for e in events:
    if e['h']==21 and e['event']=='envelope':
     name='ABCD'[roles.index(u)]
     value=(name,e['data']['proposal']['pol_round'])
     check(named.setdefault(e['r'],value)==value,'single sender at a round')
  n=blocks[20]['Round']+1
  check(sorted(named)==list(range(n)),'all rounds have proposals')
  result['split_turns']={'roles':''.join(named[r][0] for r in range(n)),
                         'prior_proof':[named[r][1] for r in range(n)]}
 if case=='quiet':
  q=row['quiet']['period'];check(p99/1000==q['p99_ms'] and len(observed)==q['seen'],'omission cohort')
  pools=collections.defaultdict(list)
  for h in range(21,41):pools[str(blocks[h-1]['Round'])].append(gap(h))
  result['read_gaps_us']={k:summary(v)for k,v in sorted(pools.items())}
  check(sum(sum(v)for v in pools.values())==end-begin,'elapsed period')
 else:
  check(p99/1000==row['metrics']['lag_ms_99'],'injection p99')
 return result
def main():
 parser=argparse.ArgumentParser()
 parser.add_argument('--record',action='store_true')
 p=parser.parse_args()
 data={}
 for name in ('quiet','quiet512','medium','large','logcheck','loaded','compare','curve','steady','overload'):
  d=R/'data'/name
  if not d.is_dir():continue
  data[name]=[one(d,r) for r in j(R/'results'/(name+'.json'))['attempts'] if r['completed']]
  print(name,len(data[name]),'cohorts',flush=True)
 dest=R/'readgaps.json'
 if p.record:
  with dest.open('x',encoding='utf8',newline='\n')as f:json.dump(data,f,indent=2);f.write('\n')
 else:check(j(dest)==data,'block attribution')
if __name__=='__main__':main()
