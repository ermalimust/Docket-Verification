from pathlib import Path
import json, statistics as st, sys

def tables(evidence):
 groups=json.loads(Path(evidence).read_bytes())
 assert len(groups)==6
 for rate in (128,512):
  triples=[{r['arm']:r for r in g['rows']} for g in groups if g['rows'][0]['rate']==rate]
  assert len(triples)==3
  print(rate,'requests/s')
  print('arm group rounds late_heights seconds20 blocks32 within2 planned plan_p99_ms read unseen_ack')
  for arm in 'PCT':
   for group in triples:
    z=group[arm];i=z['injection'];f=z['fixed'];t=z['period']
    print(arm,z['rep'],z['extra_rounds'],z['late_heights'],round(t['seconds'],3) if t else 'NA',
          f['blocks'] if f else 'NA',i['within2'],i['planned'],i['plan_p99_ms'],i['seen'],z['ack_unread'])
   for key,get in [('20-commit seconds',lambda z:z['period'] and z['period']['seconds']),
                   ('fixed-window block rate',lambda z:z['fixed']['block_rate']),
                   ('deadline percent',lambda z:100*z['injection']['within2']/z['injection']['planned']),
                   ('observed schedule p99 ms',lambda z:z['injection']['plan_p99_ms'])]:
    v=[get(t[arm]) for t in triples]
    if None not in v:print(arm,key,'median',round(st.median(v),3),'range',round(min(v),3),round(max(v),3))
  for other in 'PC':
   delta=[g['T']['injection']['within2']-g[other]['injection']['within2'] for g in triples]
   print('Work minus',other,'on-time counts',delta)

if __name__=='__main__':
 tables(Path(sys.argv[1]) if len(sys.argv)>1 else Path(__file__).with_name('evidence.json'))
