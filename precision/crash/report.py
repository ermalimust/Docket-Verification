"""Recount the double-crash tables from the published traces with Python 3.11+.
This interpreter-only pass is independent of the signed replay in check.py.
"""
from pathlib import Path
from collections import Counter
from statistics import median
import argparse, base64, csv, gzip, hashlib, io, json, math, sys
HERE=Path(__file__).resolve().parent
LABELS={'T':'Work','P':'Stock','C':'Carousel'}
def ensure(x,desc):
 if not x:raise ValueError(desc)
def sha(f):
 with open(f,'rb')as s:return hashlib.file_digest(s,'sha256').hexdigest()
def load(f):
 if f.suffix=='.gz':
  with gzip.open(f,'rb')as g:return json.load(g)
 return json.loads(f.read_bytes())
def ratio(a,b):return round(a/b,6) if b else None
def msec(times):
 if not times:return None
 times.sort()
 return times[(99*len(times)+99)//100-1]/1000
def window(z,a,u,v,fixed_height):
 d=z['cell'];R=z['Response'];n=len(R);rate=d['rate'];end=d['seconds']*10**6
 if u<0 or v<=u:return None
 # A release at exactly the upper endpoint belongs to the next window.
 lo=min(n,(u*rate+999999)//1000000);hi=min(n,(v*rate+999999)//1000000)
 received=[i for i in range(lo,hi) if i in a]
 n2=sum(a[i]<=2000000+(i*1000000)//rate for i in received)
 blocks=20 if fixed_height else sum(u<t['Us']<=v for t in z['Blocks'])
 return dict(begin_us=u,end_us=v,seconds=(v-u)/1e6,fully_loaded=v<=end,blocks=blocks,
    block_rate=ratio(1000000*blocks,v-u),planned=hi-lo,sent=sum(R[i][0]>=0 for i in range(lo,hi)),
    seen=len(received),within2=n2,share2=ratio(n2,hi-lo),
    p99_ms=msec([a[i]-R[i][0] for i in received]),
    plan_p99_ms=msec([a[i]-i*1000000//rate for i in received]))
def row(z,ids):
 c=z['cell'];B=z['Blocks'];log=z['meta'];R=z['Response'];D=c['seconds']*10**6
 ensure(len(B)>=40 and len(R)==c['rate']*c['seconds'] and z['First']==6,'coverage')
 ensure(len(log['events'])==len(ids)==7 and len(z['Peers'])==5,'validator count')
 a={};seen=set();last=-1
 for h,b in enumerate(B,1):
  ensure(b['Height']==h and b['Author']in ids and b['Round']>=0,'block sequence')
  if h>=21:
   ensure(b['Author'] in sorted(ids)[2:],'author must be live')
   ensure(sorted(t['validator_address'] for t in b['Signatures']if t['block_id_flag']==2)==sorted(ids)[2:],'surviving signatures')
  if b['Us']>=0:
   ensure(b['Us']>=last and z['First']<h<=z['LastSeen'],'read clock')
   last=b['Us']
  for i in b['Users']:
   ensure(0<=i<len(R) and i not in seen,'foreign/duplicate request')
   seen.add(i)
   if b['Us']>=0:
    ensure(0<=R[i][0]<=b['Us'],'dispatch order')
    a[i]=b['Us']
 dead=[ids.index(q) for q in sorted(ids)[:2]]
 live=set(range(7))-set(dead)
 ensure({i[0] for i in z['Peers']}==live,'replicas')
 ensure(set(map(int,log['cuts']))==set(dead),'cut set')
 for i in dead:
  d=log['cuts'][str(i)]
  ensure(d['block']==B[19]['Hash']and d['height']==20 and d['pvHeight']<=20,'commit at cut')
  codes=[-9]*(2 if c['arm']=='T' else 3)
  ensure(d['exit']==codes==list(log['processes'][i].values()),'termination receipt')
  ensure(all(e['h']<=20 for e in log['events'][i]+log['views'][i]),'post-crash activity')
 for i in live:ensure(all(k is None for k in log['processes'][i].values()),'survival')
 ensure(all(e['event']!='silent'for a1 in log['events']for e in a1),'unexpected omissions')
 rounds=[b['Round']for b in B[20:40]]
 parts=dict(postcut=len(B)-20,kill_us=[log['cuts'][str(i)]['stop_us']for i in dead])
 if c['arm']=='C':
  counts=Counter()
  by={}
  for i in live:
   for v in log['views'][i]:
    h,t=v['h'],v['r']
    if 21<=h<=40 and t<=rounds[h-21]:
     counts[h,t]+=1
     by.setdefault((h,t),set()).add(v['leader'])
     if h>21 and t==0:ensure(v['endorsers']==[2,3,4,5,6],'surviving parent')
  ensure(len(by)==20+sum(rounds),'round coverage')
  parts['views_missing']=sum(5-a for a in counts.values())
  parts['divergent_first']=sum(len(t)>1 for (h,k),t in by.items()if k==0)
  parts['divergent']=sum(len(t)>1 for t in by.values())
  parts['failed_slots']=sum(all(i in (0,1)for i in t) for (h,k),t in by.items()if k<rounds[h-21])
 elif c['arm']=='P':
  parts['failed_slots']=sum((h-1+i)%7<2 for h,b in enumerate(rounds,21)for i in range(b))
 codes=Counter(x[2] for x in R)
 admitted={i for i,q in enumerate(R) if q[2]==0};read_ids=set(a)
 parts.update(unsent=codes[-3],rpc_errors=codes[-2],no_reply=codes[-1],
              rejected=sum(y for x,y in codes.items() if x>0),
              ack_unread=len(admitted-read_ids),read_no_ack=len(read_ids-admitted))
 ensure(len(admitted)+sum(parts[k] for k in ['unsent','rpc_errors','no_reply','rejected'])==len(R),'response code accounting')
 ensure(len(admitted)-parts['ack_unread']+parts['read_no_ack']==len(a), 'read coverage')
 lo=B[19]['Us'];hi=B[39]['Us']
 parts['outside_rounds']=sum(x['Round'] for x in B[z['First']:z['LastSeen']] if x['Height']<21 or x['Height']>40)
 return dict(**parts,rate=c['rate'],arm=c['arm'],rep=c['rep'],blocks=len(B),seen=len(a),
     rounds=rounds,extra_rounds=sum(rounds),late_heights=sum(k>0 for k in rounds),
     poll_errors=z['PollErrors'],ack=sum(k==0 for x,y,k in R),
     period=window(z,a,lo,hi,True),injection=window(z,a,0,D,False),fixed=window(z,a,lo,lo+32000000,False),
)
def audit_one(folder,expected,strict=True):
 label=folder.name;source=folder/'input-1.json.gz';fhash=sha(source)
 a=load(source);g=json.loads(base64.b64decode(a['Genesis']))
 ids=[q['address'] for q in g['validators']]
 ensure(a['subjects']==[min(ids)] and len(set(ids))==7,'issuer target')
 del a
 plan=load(folder/'plan.json');actual=plan['plan'][0]
 if strict:ensure(actual==expected and label==plan['suite'],'prespecified order')
 starts=[json.loads(t) for t in (folder/'started.ndjson').read_bytes().splitlines()]
 records=[json.loads(t) for t in (folder/'runs.ndjson').read_bytes().splitlines()]
 ensure(len(starts)==len(records)==len(actual),'missing cell')
 ensure(load(folder/'verified.json')['captured']==len(actual),'not all cells were captured')
 rows=[];digests=set()
 for index,(start,record,cell) in enumerate(zip(starts,records,actual),1):
  f=folder/('1-%d-%s.json.gz'%(index,cell['tag']))
  ensure(record['index']==index and record['file']==f.name and record['cell']==cell and record['status']=='ok','row identity')
  ensure(all(record[k]==v for k,v in start.items())and record['fixture']==fhash and record['sha256']==sha(f),'receipt')
  z=load(f)
  ensure(z['cell']==cell,'protocol mismatch')
  digests.add(z['Digest'])
  summary=row(z,ids)
  ensure(summary['seen']==record['observed'] and summary['blocks']==record['blocks'],'capture cross-check')
  rows.append(summary)
 ensure(len(digests)==1,'different inputs')
 return rows
def cross(rows,verified):
 ensure(len(rows)==len(verified),'number of groups')
 for group,signed in zip(rows,verified):
  ensure(group['group']==signed['group']and len(group['rows'])==len(signed['rows']),'group mismatch')
  for x,y in zip(group['rows'],signed['rows']):
   for k,z in x.items():
    if k=='votes_raw':continue
    other=y[k] if k in y else y['trace'].get(k,0)
    ensure(z==other,(group['group'],x['arm'],k,z,other))
from decimal import Decimal,ROUND_HALF_UP
def num(x,d=2):
 if x is None:return r'\textemdash{}'
 return format(Decimal(str(x)).quantize(Decimal(1).scaleb(-d),rounding=ROUND_HALF_UP),f',.{d}f')
def line(parts):return ' & '.join(map(str,parts))+r'\\'
def csvtext(data):
 buf=io.StringIO()
 w=csv.DictWriter(buf,fieldnames=list(data[0]),lineterminator='\n')
 w.writeheader();w.writerows(data)
 return buf.getvalue()
def recount(src):
 order=load(HERE/'protocol.json')['order']
 runs=[dict(group=k,rows=audit_one(src/k,g[0])) for k,g in order.items()]
 signed=load(HERE/'evidence.json')
 cross(runs,signed)
 return runs

def make(runs):
 trials=[];pairs=[];total=[];main=[];sup=[]
 for g in runs:
  d={v['arm']:v for v in g['rows']}
  ensure(set(d)==set('PCT') and len(d)==3,'triple')
  for arm in 'PCT':
   z=d[arm];i=z['injection'];f=z['fixed'];p=z['period']
   ensure(p and f and f['fully_loaded'] and i['planned']==144*z['rate'],'complete windows')
   row=dict(group=g['group'],rate=z['rate'],arm=LABELS[arm],order=g['rows'].index(z)+1,
     rounds=z['extra_rounds'],at21=z['rounds'][0],late=z['late_heights'],observed_blocks=z['blocks'],
     round_sequence=' '.join(map(str,z['rounds'])),cut1_us=z['kill_us'][0],cut2_us=z['kill_us'][1])
   for nm in ('period','fixed','injection'):
    for k,v in z[nm].items():row[nm+'_'+k]=v
   for k in ('outside_rounds','poll_errors','ack','unsent','rpc_errors','no_reply','rejected','ack_unread','read_no_ack'):
    row[k]=z[k]
   trials.append(row)
   sup.append(line([str(z['rate'])+'/'+str(z['rep']) if arm=='P' else '',LABELS[arm],z['rounds'][0],z['extra_rounds'],num(p['seconds']),f['blocks'],num(i['p99_ms']/1000),num(i['seen'],0),num(i['within2'],0)]))
  for arm in 'PC':
   a,b=d['T'],d[arm]
   sub=lambda key,x:a[key][x]-b[key][x]
   pairs.append(dict(group=g['group'],rate=a['rate'],contrast='Work minus '+LABELS[arm],
      extra_rounds=a['extra_rounds']-b['extra_rounds'],duration_us=sub('period','end_us')-sub('period','begin_us'),
      blocks32=sub('fixed','blocks'),within2=sub('injection','within2'),planned=a['injection']['planned'],
      deadline_pp=round(100*sub('injection','within2')/a['injection']['planned'],6),
      p99_ms=round(sub('injection','p99_ms'),3)))
 for rate in [128,512]:
  for arm in ['Stock','Carousel','Work']:
   rows=[r for r in trials if (r['rate'],r['arm'])==(rate,arm)]
   ensure(len(rows)==3,'matched repetitions')
   med=lambda k:median([r[k]for r in rows])
   count=med('rounds')
   br=median(20/r['period_seconds']for r in rows)
   p99=med('injection_p99_ms')/1000
   deadline=100*med('injection_within2')/med('injection_planned')
   total.append(dict(rate=rate,arm=arm,rounds=count,blocks_per_s=br,seconds20=med('period_seconds'),
                       blocks32=med('fixed_blocks'),p99_s=p99,deadline_percent=deadline))
   main.append(line([rate,arm,r'\textemdash{}',count,num(br,3),num(p99),num(deadline)]))
 return {'trials.csv':csvtext(trials),'paired.csv':csvtext(pairs),'medians.csv':csvtext(total),
         'main-rows.tex':'\n'.join(main)+'\n','supplement-rows.tex':'\n'.join(sup)+'\n'}

def main():
 ap=argparse.ArgumentParser(description=__doc__)
 ap.add_argument('--out',type=Path,help='new destination for the checked tables')
 args=ap.parse_args()
 results=make(recount(HERE/'data'))
 for k,body in results.items():
  ensure((HERE/'results'/k).read_text(encoding='utf8')==body,k)
 if args.out:
  args.out.mkdir(parents=True,exist_ok=False)
  for k,body in results.items():(args.out/k).write_text(body,encoding='utf8',newline='\n')
 print('Six triplets and both tables verified. Medians across three networks per cell.')
 print(results['medians.csv'],end='')
if __name__=='__main__':main()
