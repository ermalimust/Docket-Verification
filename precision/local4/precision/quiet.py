"""Independent accounting for paired second-period proposal suppression.
Indices in output are canonical ranks, not public network endpoints."""
from metrics import q,ms,frac
def require(ok,reason):
 if not ok:raise ValueError(reason)
def ideal(a,blocks=20,k=2):
 # Closed-form pre-debit score derived from cumulative turns.
 counts=[0]*len(a);t=0;out=[];W=sum(a)
 for _ in range(blocks):
  choices=[]
  while True:
   t+=1
   v=max((i for i in range(len(a))if i not in choices),key=lambda i:t*a[i]-W*counts[i])
   counts[v]+=1;choices.append(v)
   if v>=k:break
  out.append(choices)
 return out
def evaluate(r,ids,tr,seen):
 c=r['cell'];a=sorted(ids);meta=r['meta'];events=meta['events'];R=r['Response']
 require(c['n']==7 and c['period']==20 and c['case']=='quiet' and c['profile']=='first'
         and c['arm']=='T' and c['mode'] in ('work','flat') and c['budget']==3 and len(tr)>=40,'wrong exposure')
 want=[64 if c['mode']=='work'else 16]+[16]*6
 require(tr[20]['prior']>=2 and all(x['weights']==want for x in tr[20:40]),'actual bonus')
 S=set(a[:2]);drops=set();votes={}
 for idx,log in enumerate(events):
  who=ids[idx]
  plan=meta['plan'][idx]
  act={(z['Height'],z['Round'])for z in plan if z['Point']=='silent' and z['Action']=='drop'}
  require(act==({(h,t)for h in range(21,41)for t in range(7)} if who in S else set()),'suppression plan')
  for e in log:
   h,t=e['h'],e['r'];key=(h,t,who)
   if e['event']=='silent':
    require(who in S and (h,t) in act and e['data']==who and key not in drops,'invalid omission')
    drops.add(key)
   elif e['event']=='signed' and 21<=h<=40:
    votes[key+(e['data']['type'],)]=e['data']['block_id']['hash']
 predicted=ideal(want);byheight=[];expected=set()
 for x,model in zip(tr[20:40],predicted):
  h=x['h'];turns=x['turns'];d=x['round']
  for t,who in enumerate(turns):
   if who in S and t<7:expected.add((h,t,who))
  failed=turns[:-1]
  nil=[sum((votes.get((h,t,v,1))=='')for v in a)for t in range(x['born'])]
  vcount=[sum((h,t,v,p)in votes for t in range(d+1)for p in (1,2))for v in a[:2]]
  commit=[int(votes.get((h,d,v,2))==r['Blocks'][h-1]['Hash'])for v in a[:2]]
  seq=[a.index(y)for y in turns]
  byheight.append(dict(height=h,turns=seq,predicted=model,read_us=x['us'],creation=x['born'],decision=d,
         suppressed=sum(key[0]==h for key in drops),failed_favored=sum(v in S for v in failed),
         voted=vcount,precommitted=commit,nil_prevotes=nil,matched=(model==seq and d==x['born'])))
 lo=tr[19]['us'];hi=tr[39]['us'];end=c['seconds']*10**6
 limit=c['rate']
 def window(t0,t1):
  if not (0<=t0<t1):return None
  top=min(end,t1)
  cohort=[i for i in range(len(R))if t0<=i*1000000//limit<top]
  observed=[i for i in cohort if i in seen]
  met=sum(seen[i]-i*1000000//limit<=2000000 for i in observed)
  n=sum(t0<x['us']<=t1 for x in tr)
  return dict(begin_us=t0,end_us=t1,seconds=(t1-t0)/1e6,fully_loaded=(t1<=end),
              blocks=n,block_rate=frac(n*1000000,t1-t0),planned=len(cohort),
              sent=sum(R[i][0]>=0 for i in cohort),seen=len(observed),within2=met,share2=frac(met,len(cohort)),
              p99_ms=ms(q([seen[i]-R[i][0]for i in observed],.99)),
              plan_p99_ms=ms(q([seen[i]-i*1000000//limit for i in observed],.99)))
 w=window(lo,hi)
 # Coincident reads at an endpoint do not change the height denominator.
 if w:w.update(blocks=20,block_rate=frac(20*1000000,hi-lo))
 return dict(period=w,fixed=window(lo,lo+32000000),injection=window(0,end),
             predicted=sum(len(u)-1 for u in predicted),failed=sum(b['creation'] for b in byheight),
             unsuccessful_favored=sum(b['failed_favored']for b in byheight),
             affected=sum(b['creation']>0 for b in byheight),observed_drops=len(drops),
             missing_drops=len(expected-drops),additional_drops=len(drops-expected),
             uncovered=sum(b['decision']>=7 for b in byheight),matches=sum(b['matched']for b in byheight),
             signed_member_heights=sum(int(qty>0) for b in byheight for qty in b['voted']),
             nonnil_precommits=sum(sum(b['precommitted'])for b in byheight),byheight=byheight)
if __name__=='__main__':
 for a,k in [([16]*7,2),([64]+[16]*6,2),([16]*4,1),([64]+[16]*3,1)]:
  z=ideal(a,k=k);print(a,sum(len(u)-1 for u in z),[len(u)-1 for u in z])

