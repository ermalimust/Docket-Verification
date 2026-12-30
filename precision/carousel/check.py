"""Reconstruct the seven-validator, two-omission experiment. Offline only."""
from pathlib import Path
from collections import Counter, defaultdict
import argparse, json, os, sys, subprocess, statistics as st
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
import verify as v
from verify import check, read, enc, U, ident
from metrics import ms, frac, q
from quiet import evaluate
sys.path.insert(0,str(HERE/'harness'))
import design
def observation(r,seen):
 R=r['Response'];rate=r['cell']['rate'];end=r['cell']['seconds']*1000000
 tr=r['Blocks'];lo=tr[19]['Us'];hi=tr[39]['Us']
 def window(a,b,period=False):
  if not 0<=a<b:return None
  cohort=[i for i in range(len(R)) if a<=i*1000000//rate<min(end,b)]
  observed=[i for i in cohort if i in seen]
  met=sum(seen[i]-(i*1000000//rate)<=2000000 for i in observed)
  blocks=20 if period else sum(a<t['Us']<=b for t in tr)
  d=dict(begin_us=a,end_us=b,seconds=(b-a)/1000000,fully_loaded=b<=end,blocks=blocks,
         block_rate=frac(blocks*1000000,b-a),planned=len(cohort),sent=sum(R[i][0]>=0 for i in cohort),
         seen=len(observed),within2=met,share2=frac(met,len(cohort)),
         p99_ms=ms(q([seen[i]-R[i][0] for i in observed],.99)),
         plan_p99_ms=ms(q([seen[i]-i*1000000//rate for i in observed],.99)))
  return d
 return dict(period=window(lo,hi,True),injection=window(0,end),fixed=window(lo,lo+32000000))
def check_votes(g,r,ids,tools):
 ranks=sorted(ids);logs=r['meta']['events']
 signed=defaultdict(dict);omitted=set();proposed=set();votes=[[] for _ in ids]
 for slot,events in enumerate(logs):
  who=ids[slot];i=ranks.index(who)
  for line in events:
   h,k,d=line['h'],line['r'],line['data']
   key=(h,k,i)
   check(1<=h<=41 and k>=0,'signer log range')
   if line['event']=='signed':
    check(d['height']==h and d['round']==k and d['type']in (1,2)and d['validator_address']==who and d['validator_index']==i,'vote identity')
    check(d['type'] not in signed[key] or signed[key][d['type']]==d['block_id'],'inconsistent votes')
    signed[key][d['type']]=d['block_id'];votes[i].append(d)
   elif line['event']=='silent':
    check(21<=h<=40 and i<2 and d==who and key not in omitted,'suppression record')
    omitted.add(key)
   else:
    check(line['event']=='proposed' and not(21<=h<=40 and i<2) and len(d)==64,'unsuppressed silent proposer')
    proposed.add((h,k,i,d))
 pubs=[x['pub_key']['value'] for x in sorted(g['validators'],key=lambda z:z['address'])]
 exe=tools/('sidecheck.exe' if os.name=='nt' else 'sidecheck')
 got=int(subprocess.check_output([str(exe)],input=enc(dict(Chain=g['chain_id'],Members=pubs,Votes=votes)),timeout=120))
 check(got==sum(map(len,votes)),'signature count')
 for b in r['Blocks'][:40]:
  h=b['Height'];rr=b['Round'];bid=ident(b)
  check(sum(signed.get((h,rr,i),{}).get(2)==bid for i in range(7))>=5,'signed precommit quorum')
  check(any(z[0]==h and z[1]<=rr and z[2]==ranks.index(b['Author']) and z[3]==b['Hash'] for z in proposed),'creator in signer record')
 return signed,omitted,proposed,pubs,got
def replay(r,ids,signed,omitted,proposed,pubs):
 ranks=sorted(ids)
 records=r['meta']['views'];blocks=r['Blocks'];arm=r['cell']['arm']
 order=sorted(range(7),key=lambda i:U(pubs[i]))
 slots=[0];authors=[None]
 for b in blocks[:41]:
  slots.append(slots[-1]+1+b['Round']);authors.append(ranks.index(b['Author']))
 choices=defaultdict(set);local={};modes=Counter()
 if arm=='C':
  check(len(records)==7 and all(records),'missing Carousel traces')
  for n,trace in enumerate(records):
   node=ranks.index(ids[n])
   for line in trace:
    h,k=line['h'],line['r'];slot=slots[h-1]+1+k
    check(1<=h<=41 and k>=0 and (h,k,node) not in local,'Carousel record range')
    pool=order;recent=[];at=0;endorse=line['endorsers'] or []
    if h==1 or k:
     mode='rr';winner=order[slot%7];check(not endorse,'fallback endorsers')
    else:
     mode='endorsers';parent=blocks[h-2]
     check(endorse==sorted(set(endorse))and len(endorse)>=5,'endorser count')
     for i in endorse:
      check(signed[h-1,parent['Round'],i].get(2)==ident(parent),'parent endorsement has no signed vote')
     a=h-1
     while a>0 and len(recent)<2:
      if authors[a] not in recent:recent.append(authors[a])
      a-=1
     at=slots[a]
     pool=[i for i in order if i in endorse and i not in recent]
     winner=pool[at%len(pool)]
    check((line['slot'],line['mode'],line['removed'] or [],line['at'],line['pool'],line['leader'])==
          (slot,mode,recent,at,pool,winner),'incorrect Carousel choice')
    local[h,k,node]=winner;choices[h,k].add(winner);modes[mode]+=1
  for h in range(1,41):
   check(any((h,u)in choices for u in range(blocks[h-1]['Round']+1)),'missing leader trace at height')
 else:check(arm=='P' and not any(records),'unexpected leader trace')
 def leader(h,k,i):return (h-1+k)%7 if arm=='P' else local.get((h,k,i))
 for h,k,i in omitted|{x[:3] for x in proposed}:
  check(leader(h,k,i)==i,'signer does not match local leader')
 expected=set()
 for h in range(21,41):
  for k in range(blocks[h-1]['Round']+1):
   for i in (0,1):
    if leader(h,k,i)==i:expected.add((h,k,i))
 def count_when(fun):return sum(any(fun(h,k,i) for k in range(blocks[h-1]['Round']+1)) for h in range(21,41) for i in (0,1))
 present=count_when(lambda h,k,i:bool(signed.get((h,k,i))))
 agreed=count_when(lambda h,k,i:k==blocks[h-1]['Round'] and signed.get((h,k,i),{}).get(2)==ident(blocks[h-1]))
 lost={(h,k)for h in range(21,41)for k in range(blocks[h-1]['Round'])}
 skipped={(h,k)for h,k,i in omitted}
 split={u for u,leaders in choices.items()if len(leaders)>1 and 21<=u[0]<=40}
 separate=dict(lost_with_omission=len(lost&skipped),lost_split_without_omission=len((lost&split)-skipped),
               lost_other=len(lost-(skipped|split)),lost_both=len(lost&skipped&split),committing_split=len(split-lost),
               omission_at_commit=len(skipped-lost))
 return dict(**separate,observed_drops=len(omitted),missing_drops=len(expected-omitted),additional_drops=len(omitted-expected),
             signed_member_heights=present,nonnil_precommits=agreed,choices=sum(modes.values()),modes=dict(modes),
             divergent=sum(len(t)>1 for t in choices.values()),rounds_with_views=len(choices),
             period_divergent=sum(len(t)>1 for (h,k),t in choices.items()if 21<=h<=40),
             view_holes=sum((h,k,i) not in local for h in range(1,41) for k in range(blocks[h-1]['Round']+1)for i in range(7)) if arm=='C' else None)

def audit_row(f,prepared,tools):
 a,g,ids,_,_=prepared
 r=read(f);c=r['cell'];arm=c['arm'];m=r['meta']
 check(c['n']==7 and c['case']=='quiet' and c['profile']=='first' and c['period']==20 and c['budget']==3,'omission design')
 check(a['subjects']==[min(ids)] and len(a['Inputs'])==c['rate']*c['seconds'],'work allocation')
 check(not m['cuts'] and m['mesh']==42 and len(r['Blocks'])>=40 and len(m['events'])==7,'experiment coverage')
 check(m['timeouts']==dict(timeout_propose='3s',timeout_prevote='1s',timeout_precommit='1s',
       timeout_propose_delta='500ms',timeout_prevote_delta='500ms',timeout_precommit_delta='500ms',timeout_commit='100ms',skip_timeout_commit=False),'timeout drift')
 seen=v.sender(a,r)
 # Both controls use the stock application encoding. Only the application
 # replay uses P here. The leader trace is checked under its own rule.
 app=r if arm!='C' else r|dict(cell=c|dict(arm='P'))
 tr=v.schedule(*prepared,app)
 seq=r['Blocks'][20:40];ranks=sorted(ids)
 check(all(x['Author'] not in ranks[:2] for x in seq),'a silent validator created a block')
 out=observation(r,seen)
 if arm=='T':
  check(not any(m['views']),'control views on Work')
  v.trace(g,ids,r,tr)
  z=v.native_trace(a,g,r,tools)
  e=evaluate(r,ids,tr,seen)
  for k in out:check(e[k]==out[k],'time-window mismatch')
  check(e['uncovered']==0,'uncovered Work round')
  stats={k:e[k]for k in ('observed_drops','missing_drops','additional_drops','matches','signed_member_heights','nonnil_precommits','failed','predicted')}
  stats['votes_verified']=z['votes']
  lost={(h,k)for h in range(21,41)for k in range(r['Blocks'][h-1]['Round'])}
  skipped={(x['h'],x['r'])for line in m['events']for x in line if x['event']=='silent'}
  stats.update(lost_with_omission=len(lost&skipped),lost_split_without_omission=0,lost_other=len(lost-skipped),
               lost_both=0,committing_split=0,omission_at_commit=len(skipped-lost))
 else:
  check(not any(m['plan']) and not m['rules'],'unexpected Docket settings')
  signed,skips,proposals,pubs,count=check_votes(g,r,ids,tools)
  stats=replay(r,ids,signed,skips,proposals,pubs)
  stats['votes_verified']=count
 check(stats['signed_member_heights']==40,'not voting throughout')
 return dict(arm=arm,rate=c['rate'],rep=c['rep'],trace=stats,
             rounds=[x['Round'] for x in seq],extra_rounds=sum(x['Round'] for x in seq),
             late_heights=sum(x['Round']>0 for x in seq),blocks=len(tr),seen=len(seen),poll_errors=r['PollErrors'],
             outside_rounds=sum(b['Round'] for b in r['Blocks'] if b['Us']>=0 and not 21<=b['Height']<=40),
              ack=sum(q[2]==0 for q in r['Response']),
              unsent=sum(it[2]==-3 for it in r['Response']),
              rpc_errors=sum(it[2]==-2 for it in r['Response']),
              no_reply=sum(it[2]==-1 for it in r['Response']),
              rejected=sum(it[2]>0 for it in r['Response']),
              ack_unread=sum(it[2]==0 and i not in seen for i,it in enumerate(r['Response'])),
              read_no_ack=sum(r['Response'][i][2]!=0 for i in seen),**out)
def audit_group(root,tools,protocol):
 label=root.name
 plan=read(root/'plan.json')
 check(plan['suite']==label and plan['mode']=='five-host-ssh','wrong capture')
 check(plan['plan']==protocol['order'][label]==design.jobs(label),'plan')
 check(plan['binaries']==protocol['binaries']['linux'],'binaries')
 check(plan['drivers']=={k:h for k,h in protocol['components'].items() if k.endswith('.py')},'drivers')
 check(read(root/'verified.json')==dict(suite=label,mode=plan['mode'],cells=3,captured=3,failed=0),'completion')
 check(read(root/'deployment.json')==dict(mode=plan['mode'],validated=True,workers=[dict(os='linux',cpu=4)]*4),'placement')
 start=v.lines(root/'started.ndjson');end=v.lines(root/'runs.ndjson')
 check(len(start)==len(end)==3,'missing attempts')
 source=root/'input-1.json.gz';prepared=v.fixture(source)
 files={'plan.json','input-1.json.gz','deployment.json','verified.json','started.ndjson','runs.ndjson'}
 rows=[]
 for i,(a,b,c)in enumerate(zip(start,end,plan['plan'][0]),1):
  name='1-%d-%s.json.gz'%(i,c['tag']);files.add(name)
  check(a['index']==i and a['group']==1 and a['cell']==c and a['file']==name and a['fixture']==v.digest(source),'matched fixture')
  f=root/name
  check(all(b[k]==val for k,val in a.items()) and b['status']=='ok' and b['sha256']==v.digest(f),'completion receipt')
  check(read(f)['cell']==c,'comparison assignment')
  x=audit_row(f,prepared,tools)
  check(x['blocks']==b['blocks'] and x['seen']==b['observed'] and x['rounds'][0]==b['target_round'],'raw counts')
  rows.append(x)
  print(label,c['tag'],x['extra_rounds'],x['injection']['within2'],x['injection']['planned'],flush=True)
 check(set(f.name for f in root.iterdir())==files,'unexpected evidence files')
 go=v.program(tools,'blocks',root)
 check(go['runs']==3 and sum(z['blocks']for z in rows)==go['blocks'],'block replay coverage')
 return dict(group=label,rows=rows,verified=go)
def main():
 ap=argparse.ArgumentParser()
 ap.add_argument('tools',type=Path,help='directory containing blocks, audit and sidecheck')
 ap.add_argument('--data',type=Path,default=HERE/'data')
 ap.add_argument('--output',type=Path)
 a=ap.parse_args()
 contract=read(HERE/'protocol.json')
 for k,h in contract['components'].items():
  if k.endswith('.py'):check(v.digest(HERE/'harness'/k)==h,'driver source')
 for k,h in contract['source'].items():check(v.digest(HERE/k)==h,'frozen source')
 rows=[audit_group(a.data.resolve()/s,a.tools.resolve(),contract) for s in contract['order']]
 out=json.dumps(rows,indent=2)+'\n'
 if a.output:a.output.write_text(out,encoding='utf8',newline='\n')
 ref=HERE/'evidence.json'
 if ref.exists():check(read(ref)==rows,'published counts')
 print('Verified',sum(e['verified']['runs'] for e in rows),'networks and',sum(e['verified']['blocks']for e in rows),'blocks.')
if __name__=='__main__':main()
