"""Recount the omission tables from the published traces with Python 3.11+.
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
 ensure(len(log['events'])==len(ids)==7 and len(z['Peers'])==7,'validator count')
 a={};seen=set();last=-1
 for h,b in enumerate(B,1):
  ensure(b['Height']==h and b['Author']in ids and b['Round']>=0,'block sequence')
  if 21<=h<=40:ensure(b['Author'] not in sorted(ids)[:2],'proposal omission')
  if b['Us']>=0:
   ensure(b['Us']>=last and z['First']<h<=z['LastSeen'],'read clock')
   last=b['Us']
  for i in b['Users']:
   ensure(0<=i<len(R) and i not in seen,'foreign/duplicate request')
   seen.add(i)
   if b['Us']>=0:
    ensure(0<=R[i][0]<=b['Us'],'dispatch order')
    a[i]=b['Us']
 omits=set();voting=set();count=0
 for i,events in enumerate(log['events']):
  for e in events:
   if e['event']=='signed':
    count+=1
    if 21<=e['h']<=40 and ids[i]in sorted(ids)[:2]:voting.add((i,e['h']))
   if e['event']=='silent':
    key=(i,e['h'],e['r'])
    ensure(ids[i]in sorted(ids)[:2] and 21<=e['h']<=40 and key not in omits,'unplanned omission')
    omits.add(key)
 ensure(len(voting)==40,'the two omitted proposers must keep voting')
 by={};views=0
 for trace in log['views']:
  for t in trace:
   views+=1
   if 21<=t['h']<=40:by.setdefault((t['h'],t['r']),set()).add(t['leader'])
 rounds=[b['Round'] for b in B[20:40]]
 parts=Counter()
 for h in range(21,41):
  for k in range(B[h-1]['Round']+1):
   split=len(by.get((h,k),set()))>1
   drop=any((i,h,k)in omits for i in range(7))
   if k==B[h-1]['Round']:
    parts['committing_split']+=int(split)
    parts['omission_at_commit']+=int(drop)
   else:
    parts['lost_with_omission']+=int(drop)
    parts['lost_split_without_omission']+=int(split and not drop)
    parts['lost_other']+=int(not split and not drop)
    parts['lost_both']+=int(split and drop)
 codes=Counter(x[2] for x in R)
 admitted={i for i,q in enumerate(R) if q[2]==0};read_ids=set(a)
 parts.update(unsent=codes[-3],rpc_errors=codes[-2],no_reply=codes[-1],
              rejected=sum(y for x,y in codes.items() if x>0),
              ack_unread=len(admitted-read_ids),read_no_ack=len(read_ids-admitted))
 ensure(len(admitted)+sum(parts[k] for k in ['unsent','rpc_errors','no_reply','rejected'])==len(R),'response code accounting')
 ensure(len(admitted)-parts['ack_unread']+parts['read_no_ack']==len(a), 'read coverage')
 lo=B[19]['Us'];hi=B[39]['Us']
 parts['outside_rounds']=sum(x['Round'] for x in B[z['First']:z['LastSeen']])-sum(rounds)
 return dict(**parts,rate=c['rate'],arm=c['arm'],rep=c['rep'],blocks=len(B),seen=len(a),
     rounds=rounds,extra_rounds=sum(rounds),late_heights=sum(k>0 for k in rounds),
     poll_errors=z['PollErrors'],ack=sum(k==0 for x,y,k in R),
     period=window(z,a,lo,hi,True),injection=window(z,a,0,D,False),fixed=window(z,a,lo,lo+32000000,False),
     observed_drops=len(omits),signed_member_heights=len(voting),choices=views,
     period_divergent=sum(len(t)>1 for t in by.values()),votes_raw=count)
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
def flat(groups):
 out=[]
 for group in groups:
  for order,source in enumerate(group['rows'],1):
   # check.py nests its signer diagnostics. The independent recount stores them directly.
   t=source.get('trace',{}) | source
   d=dict(group=group['group'],offer=t['rate'],order=order,rule=LABELS[t['arm']],
    drops=t['observed_drops'],rounds=t['extra_rounds'],delayed_heights=t['late_heights'],
    divergent_rounds=t['period_divergent'] if t['arm']=='C' else '',voting_heights=t['signed_member_heights'],
    acknowledged=t['ack'],poll_errors=t['poll_errors'])
   for k in ['outside_rounds','unsent','rpc_errors','no_reply','rejected','ack_unread','read_no_ack','lost_with_omission','lost_split_without_omission','lost_other','lost_both','committing_split','omission_at_commit']:
    d[k]=t.get(k,0)
   ensure(d['rounds']==d['lost_with_omission']+d['lost_split_without_omission']+d['lost_other'],'round partition')
   for k in ['period','fixed','injection']:
    for name in ['blocks','seconds','fully_loaded','block_rate','planned','sent','seen','within2','share2','p99_ms','plan_p99_ms']:
     d[k+'_'+name]=t[k].get(name) if t[k] else None
   out.append(d)
 return out
def aggregate(groups):
 data=flat(groups);summary=[];pairs=[]
 for rate in sorted({x['offer']for x in data}):
  matched=[{x['rule']:x for x in data if x['group']==g['group']}for g in groups if g['rows'][0]['rate']==rate]
  for arm in ('Stock','Carousel','Work'):
   series=[group[arm] for group in matched]
   v=dict(offer=rate,rule=arm,networks=len(series))
   for k in ('drops','rounds','delayed_heights','period_seconds','period_block_rate','injection_p99_ms','injection_share2'):
    ns=[x[k] for x in series]
    if None in ns:continue
    v.update({k+'_median':median(ns),k+'_min':min(ns),k+'_max':max(ns)})
   summary.append(v)
   if arm!='Work':
    for pair in matched:
     w=pair['Work'];y=pair[arm];ds=dict(group=w['group'],offer=rate,contrast='Work minus '+arm)
     for k in ('drops','rounds','period_seconds','period_block_rate','injection_p99_ms','injection_within2'):
      ds[k]=round(w[k]-y[k],6) if w[k]!=None and y[k]!=None else None
     ds['deadline_pp']=100*ds['injection_within2']/w['injection_planned']
     pairs.append(ds)
 return summary,pairs
def csvtext(rows):
 s=io.StringIO();f=csv.DictWriter(s,fieldnames=list(dict.fromkeys(k for z in rows for k in z)),lineterminator='\n')
 f.writeheader();f.writerows(rows);return s.getvalue()
def outputs(groups):
 a,b=aggregate(groups)
 return {'trials.csv':csvtext(flat(groups)),'summary.csv':csvtext(a),'paired.csv':csvtext(b)}
def main():
 p=argparse.ArgumentParser()
 p.add_argument('--out',type=Path,help='optional output directory')
 args=p.parse_args()
 contract=load(HERE/'protocol.json')
 groups=[]
 for name,(cells,)in contract['order'].items():
  rows=audit_one(HERE/'data'/name,cells)
  groups.append(dict(group=name,rows=rows))
 cross(groups,load(HERE/'evidence.json'))
 for f,x in outputs(groups).items():
  if args.out:
   args.out.mkdir(exist_ok=True,parents=True)
   (args.out/f).write_text(x,encoding='utf8',newline='\n')
  src=HERE/'results'/f
  ensure(src.read_text('utf8')==x,'published table differs: '+f)
 print('offer   group    policy     omissions   rounds    20-block s    p99 s     within 2 s / planned')
 for r in flat(groups):
  sec='NA' if r['period_seconds']==None else '%.2f'%r['period_seconds']
  print('%5s   %-6s   %-9s   %5d     %5d       %7s     %6.2f      %5d / %5d'%
    (r['offer'],r['group'],r['rule'],r['drops'],r['rounds'],sec,r['injection_p99_ms']/1000,r['injection_within2'],r['injection_planned']))
 print('All 18 cells and three CSV files agree with the signed replay report.')
if __name__=='__main__':main()
