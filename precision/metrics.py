"""Finite-window, request and service metrics. No flow controls or secrets."""
import bisect,math,statistics as st
from collections import Counter
def q(x,p=0.5):
 if not x:return None
 return sorted(x)[max(0,math.ceil(len(x)*p)-1)]
def ms(u):return None if u is None else round(u/1000,3)
def frac(n,d):return round(n/d,6) if d else None
def slope(x):
 n=len(x);m=(n-1)/2
 return sum((i-m)*y for i,y in enumerate(x))/sum((i-m)**2 for i in range(n))
def stats(r,ids,seen,tr,rec):
 c=r['cell'];m=r['meta'];dur=c['seconds'];rate=c['rate'];R=r['Response'];N=len(R);end=dur*10**6
 sent=[i for i,(s,a,k) in enumerate(R) if s>=0];ok=[i for i in sent if R[i][2]==0]
 seenAt=sorted(seen.values());ackAt=sorted(R[i][1] for i in ok)
 resolvedAt=sorted(max(seen[i],R[i][1])for i in ok if i in seen)
 def at(t):return bisect.bisect_right(seenAt,t)
 def pend(t):return bisect.bisect_right(ackAt,t)-bisect.bisect_right(resolvedAt,t)
 def delays(which):return [seen[i]-R[i][0] for i in which if i in seen]
 lag=delays(sent);scheduled=[t-(i*10**6//rate)for i,t in seen.items()]
 found=[x for x in tr if 0<=x['us']<=end];cut=r['LastSeen']
 d=dict(planned=N,sent=len(sent),positive=len(ok),negative=sum(x>0 for _,_,x in R),
        ambiguous=sum(x in (-1,-2)for _,_,x in R),transport=sum(x==-1 for _,_,x in R),rpc=sum(x==-2 for _,_,x in R),
        unsent=N-len(sent),observed=len(seen),seen_in=at(end),unseen=N-len(seen),
        acknowledged_unseen=sum(i not in seen for i in ok),unknown_seen=sum(R[i][2]!=0 for i in seen),
        at_end_acknowledged_unseen=pend(end),ack_pending_at_5s=pend(end+5000000),lag_ms_50=ms(q(lag)),lag_ms_95=ms(q(lag,.95)),
        lag_ms_99=ms(q(lag,.99)),scheduled_ms_99=ms(q(scheduled,.99)),delivery=frac(len(seen),N),
        throughput=frac(at(end),dur),poll_errors=r['PollErrors'],poll_end_sec=round(r['EndUs']/1e6,6),
        start_height=r['First'],last_read=cut,verified_height=len(tr),blocks=len(found),
        nonzero=sum(x['round']>0 for x in found),late_creation=sum(x.get('born',0)>0 for x in found),
        relayed=sum(x.get('born')is not None and x['round']>x['born'] for x in found),
        unequal=sum(len(set(x.get('weights',[])))>1 for x in found),
        settled=sum(x['h']>c['period'] for x in found),
        event_max=max((x['event']for x in tr),default=0),extra_max=max((x['extra']for x in tr),default=0),
        event_end=tr[cut-1]['event'],extra_end=tr[cut-1]['extra'],postperiod_users=sum(x['num']for x in found if x['h']>c['period']),
        postperiod_authors=[sum(x['author']==a and x['h']>c['period'] for x in found)for a in ids],
        users_per_block=frac(at(end),len(found)),duplicate_or_other=sum(k not in [-3,-2,-1,0,1] for _,_,k in R),
        late_dispatch_p99_ms=ms(q([R[i][0]-i*10**6//rate for i in sent],.99)),
        ack_p99_ms=ms(q([R[i][1]-R[i][0] for i in ok],.99)))
 for gap in [.5,1,2,5,10,25]:
  d['by_'+str(gap)+'s']=sum(x<=gap*1e6 for x in scheduled)
  d['read_plus_'+str(gap)+'s']=at(end+gap*10**6)
 for k in (0.5,0.75,0.875,1):
  d['rate_at_'+str(k)]=frac(at(k*end),k*dur)
  d['outstanding_at_'+str(k)]=round(k*N)-at(k*end)
 windows=[];length=12 if dur==96 else dur/4.
 for i in range(round(dur/length)):
  lo=int(i*length*1e6);hi=int((i+1)*length*1e6)
  dispatch=[j for j in sent if lo<=R[j][0]<hi]
  delays_i=delays(dispatch)
  grid=range(lo+100000,hi+1,100000)
  outstanding=[min(N,t*rate/1e6)-at(t) for t in grid]
  ackwait=[pend(t)for t in grid]
  entry=dict(start=lo/1e6,end=hi/1e6,sent=len(dispatch),seen=len(delays_i),rate=(at(hi)-at(lo))/length,
     p50=ms(q(delays_i)),p99=ms(q(delays_i,.99)),pending_end=hi*rate/1e6-at(hi),ack_pending_end=pend(hi),
     pending_mean=round(st.mean(outstanding),4),ack_pending_mean=round(st.mean(ackwait),4))
  windows.append(entry)
 d['windows']=windows
 if dur==96:
  def middle(t,u):return ms(q(delays(i for i in sent if t*1e6<=R[i][0]<u*1e6)))
  v=slope([z['pending_mean']for z in windows[2:]])/12
  w=slope([z['ack_pending_mean']for z in windows[2:]])/12
  lhs=middle(24,48);rhs=middle(72,96)
  passed=[(at(end)-at(24000000))>=.98*72*rate,v<=rate/72.,(rhs is not None and lhs is not None and rhs<=lhs+250),100*len(seen)>=99*N]
  d.update(stable=all(passed),criteria=passed,rate72=frac(at(end)-at(24000000),72),slope=round(v,6),slope_ack=round(w,6),first24=lhs,last24=rhs)
 if rec:
  d['interruption']=rec
  if 'start_us'in rec:
   a0=rec['start_us'];a1=rec['target_us'];restart=next((u['us']+m['launcher_us']-r['StartUnixUs'] for u in m['actions']if u['action']=='app-start-request'),None)
   rec['coverage']=all([rec['under_load'],rec['during']>0,rec['unequal'],rec['beneficiary'],rec['work']>0,rec['target_users']>0])
   rec['pre_unseen']=sum(R[i][0]<a0 and i not in seen for i in ok)
   rec['hold_unseen']=sum(a0<=R[i][0]<a1 and i not in seen for i in ok)
   if restart is not None:
    rec['while_down_unknown']=sum(a0<=x<restart and k<0 for x,y,k in R)
    rec['post_restart_read']=next((t-restart for t in seenAt if t>=restart),None)
 if c['arm']=='T':
  e=c['period'];per=[]
  for i in range(0,len(tr),e):
   seq=tr[i:i+e]
   vec=seq[0]['weights']
   per.append(dict(first=i+1,blocks=len(seq),weight=vec,orders=[x['turns']for x in seq],
              tags=[x['born'] for x in seq],credit=[x['num']for x in seq],users=sum(x['num']for x in seq),
              authors=[ids.index(x['author']) for x in seq],in_window=[0<=x['us']<=end for x in seq]))
  d['periods']=per
  d['address_ranks']=[sorted(ids).index(v)for v in ids]
  d['queue']={str(depth):[min(depth,u['authors'].count(0)) for u in per[1:] if u['blocks']==e]for depth in [4,8,12]}
 return d

