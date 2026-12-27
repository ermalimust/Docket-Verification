"""Second pass over public observations, without importing the measurement code.
Writes analytical tables and independent checks. Use verify.py for signatures.
All times entering the sums are integer microseconds."""
from pathlib import Path
import argparse,collections,csv,gzip,io,json,math,statistics as st,base64,bisect
ROOT=Path(__file__).resolve().parent
def load(f):
 return json.loads(gzip.decompress(f.read_bytes()) if f.suffix=='.gz' else f.read_bytes())
def require(truth,label):
 if not truth:raise ValueError(label)
def med(xs):
 return st.median(xs) if xs else None
def quantile(x,a):
 return sorted(x)[(len(x)*a+99)//100-1]/1000 if x else None
def group(rows,names):
 g=collections.defaultdict(list)
 for row in rows:g[tuple(row[k]for k in names)].append(row)
 return g
def csvdata(rows):
 dst=io.StringIO(newline='')
 fields=list(dict.fromkeys(k for z in rows for k in z))
 w=csv.DictWriter(dst,fieldnames=fields,lineterminator='\n')
 w.writeheader()
 for row in rows:
  w.writerow({k:round(v,7)if isinstance(v,float)else v for k,v in row.items()})
 return dst.getvalue().encode()
def window_check(c,m,resp,times):
 """Independent rectangular sums. An observation at grid tick k lowers
 the count starting at k. Count every event once, then prefix-sum the
 histograms. This is independent of the bisections in metrics.py."""
 sec=c['seconds'];rate=c['rate'];ticks=10*sec;step=100_000
 span=120 if sec==96 else ticks//4
 reads=[0]*(ticks+1);acks=[0]*(ticks+1)
 def place(arr,t,v):
  k=max(1,(t+step-1)//step)
  if k<=ticks:arr[k]+=v
 dispatched=collections.defaultdict(list);sent=collections.Counter()
 for i,(tx,reply,code) in enumerate(resp):
  if tx>=0:
   sent[tx//(step*span)]+=1
   if i in times:dispatched[tx//(step*span)].append(times[i]-tx)
  if i in times:place(reads,times[i],1)
  if code==0:
   place(acks,reply,1)
   if i in times:place(acks,max(reply,times[i]),-1)
 for k in range(1,ticks+1):
  reads[k]+=reads[k-1];acks[k]+=acks[k-1]
 require(min(acks)>=0 and acks[-1]==m['at_end_acknowledged_unseen'],'pending ACKs')
 require(len(m['windows'])==ticks//span,'number of bins')
 def close(x,y):return x==y or (x is not None and y is not None and abs(x-y)<1e-7)
 pending=[];waiting=[]
 for ix,w in enumerate(m['windows']):
  j=span*ix;k=j+span
  area=sum(t*rate-10*reads[t]for t in range(j+1,k+1))/(10*span)
  wait=sum(acks[j+1:k+1])/span
  pending.append(round(area,4));waiting.append(round(wait,4))
  want=dict(start=j/10,end=k/10,sent=sent[ix],seen=len(dispatched[ix]),
       rate=(reads[k]-reads[j])*10/span,pending_end=k*rate/10-reads[k],ack_pending_end=acks[k],
       pending_mean=pending[-1],ack_pending_mean=waiting[-1],
       p50=quantile(dispatched[ix],50),p99=quantile(dispatched[ix],99))
  for field,value in want.items():
   require(close(w[field],value),('time series',ix,field,value,w[field]))
 if sec!=96:return
 # Sum of squares of (-2.5,-1.5,...,2.5) is 17.5.
 def trend(x):
  return sum(z*b for z,b in zip(x[2:],[-5,-3,-1,1,3,5]))/(35*12)
 first=quantile(dispatched[2]+dispatched[3],50);last=quantile(dispatched[6]+dispatched[7],50)
 r=reads[960]-reads[240]
 tests=[100*r>=98*72*rate,trend(pending)<=rate/72,first!=None and last!=None and last-first<=250,
        100*len(times)>=99*len(resp)]
 require(m['criteria']==tests and m['stable']==all(tests),'classification')
 for name,v in dict(first24=first,last24=last,rate72=round(r/72,6),slope=round(trend(pending),6),
                    slope_ack=round(trend(waiting),6)).items():
  require(close(m[name],v),('stability',name,v,m[name]))


def rejoin_records(head,z,rec,rejoins):
 m=z['meta'];target=m['target']
 anchors={a['index']:a for a in rec.get('later_anchor',[])}
 restored=0;seen=0;voters=set()
 for key,cut in m['cuts'].items():
  i=int(key);events=m['events'][i];offset=cut['event_count'];before=events[offset-1]
  after=events[offset:];gate=next(e for e in after if e['event']=='barrier-open')
  sign=next(e for e in after if e['event']in ('signed','envelope'))
  who=before['data']['validator_address']
  require(who not in voters and before['data']['type']==2 and before['h']==target,'cut voter')
  voters.add(who)
  repeated=sign==before
  batch=m['order'].index(i)<2*head['n']//3+1
  if head['case']!='joint':batch=True
  h=None
  if repeated:
   require(i not in anchors and gate['h']==target and gate['data']['covered']>0,'vote check')
   restored+=1
  else:
   a=anchors[i];h=a['anchor']
   require(not batch and gate['h']==h+1==a['first']==sign['h'] and gate['data']['covered']==0,'late check')
   require(after[1]['event']=='anchored' and after[1]['h']==h and sign['h']>target,'anchor position')
   seen+=1
  start=target+1 if repeated else sign['h']
  first=next((b['Height']for b in z['Blocks']if b['Height']>=start and
             any(c['validator_address']==who and c['block_id_flag']==2 for c in b['Signatures'])),None)
  if not repeated:
   require(first==anchors[i]['participation'] and anchors[i]['first_nil']==(not sign['data']['block_id']['hash']),'later signer')
  if first is not None:
   decided=z['Blocks'][first-1]
   evidence=next(c for c in decided['Signatures'] if c['validator_address']==who and c['block_id_flag']==2)
   require(any(e['event']=='signed'and e['h']==first and e['r']==decided['Round']and
               e['data']['type']==2 and e['data']['validator_address']==who and
               e['data']['block_id']=={'hash':decided['Hash'],'parts':decided['Parts']}and
               e['data']['signature']==evidence['signature']for e in after),'post-return precommit')
  rejoins.append(dict(head,member=i,first_batch=int(batch),target=target,same_vote=int(repeated),
    anchor=h,barrier_height=gate['h'],barrier_entries=gate['data']['covered'],first_sign=sign['h'],
    first_type=sign['data']['type'],first_nil=int(not sign['data']['block_id']['hash']),later_commit=first))
 require(seen==len(anchors) and restored==rec['restored'] and restored+seen==len(m['cuts']),'restart groups')
 return len(m['cuts']),seen


def interventions(head,z,rec,times,turns,phases):
 """Count distinct target voters. Retransmissions must not add votes.
 Extract dispatch cohorts and acknowledgment timing independently of
 the controller summary. No data on an unreceived packet are inferred."""
 m=z['meta'];case=head['case']
 if not z['cell']['trace']:return
 target=m['target'];block=z['Blocks'][target-1];winning={'hash':block['Hash'],'parts':block['Parts']}
 quorum=2*head['n']//3+1
 require(block['Round']==rec['decided'] and block['Height']==target and len(block['Users'])==rec['target_users'],'target')
 if 'start_us'in rec:
  offset=m['launcher_us']-z['StartUnixUs']
  stamp=lambda event:[offset+a['us']for a in m['actions']if a['action']==event]
  stop=stamp('request-stop')or stamp('hold-start')
  focus=stamp('target-all')[0]
  require(stop[0]==rec['start_us']and focus==rec['target_us'],'stop and target times')
  endpoints=[stop[0]]
  names=['before']
  if m['cuts']:
   down=stamp('stopped')[-1];launch=stamp('app-start-request')[0];barrier=stamp('resume-seen')[0]
   require(rec['dwell']==launch-down and rec['replay']==barrier-launch and rec['restart_to_all']==focus-launch,'durations')
   endpoints.extend([down,launch,barrier])
   names.extend(['stopping','stopped','reopening'])
   if case=='joint':
    quorum_time=stamp('q-ahead')[0]
    require(rec['restart_to_q']==quorum_time-launch and quorum_time<=stamp('app-start-request')[1],'quorum time')
    endpoints.append(quorum_time);names.append('quorum')
  endpoints.append(focus);names.extend(['to_target','after'])
  require(sorted(endpoints)==endpoints,'controller order')
  counter=[collections.Counter()for _ in names]
  for i,(dispatch,reply,code)in enumerate(z['Response']):
   if dispatch<0:continue
   g=bisect.bisect_right(endpoints,dispatch)
   cohort=counter[g]
   cohort['sent']+=1
   cohort['read']+=int(i in times)
   cohort['ack']+=int(code==0)
   cohort['no_reply']+=int(code==-1)
   cohort['rpc']+=int(code==-2)
   cohort['negative']+=int(code>0)
   cohort['ack_unseen']+=int(code==0 and i not in times)
   cohort['acked_before_cut_unseen']+=int(code==0 and i not in times and reply<endpoints[0])
  require(counter[0]['ack_unseen']==rec['pre_unseen'] and sum(w['ack_unseen']for w in counter[1:-1])==rec['hold_unseen'],'cohort split')
  if m['cuts']:require(counter[2]['sent']==rec['during_down'],'dispatches while down')
  for j,phase in enumerate(names):
   phases.append(dict(head,phase=phase,start=endpoints[j-1]if j else 0,end=endpoints[j]if j<len(endpoints)else None,
                **{k:counter[j][k] for k in ['sent','read','ack','no_reply','rpc','negative','ack_unseen','acked_before_cut_unseen']}))
 votes={};proposals={};duplicates=collections.Counter()
 for member,events in enumerate(m['events']):
  for e in events:
   if e['h']!=target:continue
   d=e['data'];r=e['r']
   if e['event']=='signed':
    k=r,d['type'],member
    if k in votes:
     require(votes[k]==d,'unequal retransmission')
     duplicates[r]+=1
    votes[k]=d
   if e['event']=='envelope':
    require(r not in proposals or proposals[r]==(member,d),'different proposals in experiment')
    proposals[r]=(member,d)
 def votes_for(r,t):
  return {u:v['block_id']for (j,kind,u),v in votes.items() if j==r and kind==t}
 def total(r,t,bid):return sum(b==bid for b in votes_for(r,t).values())
 def count(r,t):
  v=tuple(votes_for(r,t).values());nil=sum(not b['hash']for b in v);chosen=v.count(winning)
  return chosen,len(v)-nil-chosen,nil
 for r in range(block['Round']+1):
  author=pol=match=forwarded=proof=None
  if r in proposals:
   author,en=proposals[r];p=en['proposal'];pol=p['pol_round'];bid=p['block_id']
   require(p['round']==r and int(p['height'])==target,'proposal coordinates')
   match=int(bid==winning);forwarded=int(en['author']!=en['signer'])
   if pol>=0:
    proof=total(pol,1,bid)
    require(pol<r and proof>=quorum,'relay source votes')
  a,b,c=count(r,1);d,e,f=count(r,2)
  turns.append(dict(head,height=target,round=r,decided=block['Round'],birth=rec['birth'],sender=author,proof_round=pol,
                    winning_proposal=match,other_signer=forwarded,prior_votes=proof,pv=a,pv_other=b,pv_nil=c,
                    pc=d,pc_other=e,pc_nil=f,extra_signatures=duplicates[r]))
 if case in ('split','conflict'):
  u,v,w,_=m['order'][:4];locked=votes_for(0,2)[u];other=votes_for(1,1)[v]
  require(rec['contested']==(bool(other['hash'])and other!=locked) and rec['retained']==(votes_for(1,1)[w]==locked),'round-one votes')
  if rec['contested']:
   require(1 in proposals and proposals[1][1]['proposal']['block_id']==other,'contested envelope')
  require(rec['same']==(winning==locked),'winner comparison')


def recount(entry,dirpath,detail,windows,periods,deadlines,turns,phases,rejoins):
 c=entry['cell']
 arm=c['tag'] or c['case']
 head=dict(suite=entry['suite'],index=entry['index'],group=entry['group'],rep=c['rep'],n=c['n'],arm=arm,case=c['case'],
           variant=c['arm'],policy=c['mode'],verbose=int(c['verbose']),rate=c['rate'],seconds=c['seconds'],
           period=c['period'],budget=c['budget'],completed=int(entry['completed']))
 if not entry['completed']:
  detail.append(dict(**head,reason=entry['reason'],line=entry['line']))
  return
 m=entry['metrics'];z=load(dirpath/entry['run']);N=c['rate']*c['seconds'];clock=10**6
 end=c['seconds']*clock
 require(z['cell']==c and len(z['Response'])==N and N==m['planned'],'source trial')
 x=z['Blocks']
 active=[b for b in x if 0<=b['Us']<=end]
 # Compare the address vector in each period with every in-window
 # predecessor, including boundaries just after a reset.
 times={};later=set();old=-1;unequal=0;changed=0
 for i,b in enumerate(x):
  require(b['Height']==i+1,'block order')
  users=b['Users']
  if b['Us']>=0:
   require(b['Us']>=old,'time order')
   old=b['Us']
   for user in users:
    require(0<=user<N and user not in times,'duplicate or out-of-range work')
    times[user]=b['Us']
  elif b['Height']>z['LastSeen']:later.update(users)
  else:require(not users,'initial conditions')
  if c['arm']!='P' and i>0:
   pre=json.loads(base64.b64decode(x[i-1]['Event'],validate=True))
   weights=[v['weight']for v in pre['validators']]
   if c['arm']=='T' and c['mode']in ('work','flat'):
    require(weights==m['periods'][i//c['period']]['weight'],'period assignment')
   if 0<=b['Us']<=end:
    unequal+=int(len(set(weights))>1)
    changed+=int(pre['proposer']!=pre['validators'][0]['address'] and i%c['period']==0)
 require(not later.intersection(times),'duplicate in audit tail')
 # Each cell separates dispatch, ACK, in-window observations, complete
 # follow-up and the untimed block tail after polling has stopped.
 valid=collections.Counter();lat=[];planned_latency=[];dones=[];resp=z['Response']
 for i,(send,reply,code) in enumerate(resp):
  outcome='ack' if code==0 else {-3:'unsent',-2:'rpc',-1:'transport'}.get(code,'negative')
  bin='inside' if i in times and times[i]<=end else 'follow' if i in times else 'unseen'
  valid[outcome,bin]+=1
  if i in times:
   require(code in (0,-1)and send>=0 and times[i]>=send,'observation order')
   lat.append(times[i]-send)
   planned_latency.append(times[i]-(clock*i//c['rate']))
   dones.append(times[i])
 dones.sort()
 pairs={a+'_'+b:valid[a,b] for a in ['ack','negative','transport','rpc','unsent'] for b in ['inside','follow','unseen']}
 at=lambda t:bisect.bisect_right(dones,t)
 for key,val in dict(seen_in=at(end),observed=len(times),unseen=N-len(times),acknowledged_unseen=pairs['ack_unseen'],
                     blocks=len(active),nonzero=sum(b['Round']>0 for b in active),
                     unequal=unequal,by_2s=sum(x<=2*clock for x in planned_latency),
                     lag_ms_50=quantile(lat,50),lag_ms_95=quantile(lat,95),lag_ms_99=quantile(lat,99),
                     scheduled_ms_99=quantile(planned_latency,99),throughput=round(at(end)/c['seconds'],6)).items():
  require(m[key]==val,('cross-check',head['suite'],head['index'],key,m[key],val))
 require(len(times)==sum(len(b['Users'])for b in x if b['Us']>=0),'membership')
 window_check(c,m,resp,times)
 row=dict(head)
 row.update({k:v for k,v in m.items() if not isinstance(v,(list,dict))})
 row.update(pairs)
 for number,result in enumerate(m.get("criteria",[]),1):row["condition_"+str(number)]=int(result)
 row['by_2s_pct']=100*m['by_2s']/N
 row['final_pct']=100*len(times)/N
 row['ack_unseen_in_audit_tail']=sum(resp[i][2]==0 for i in later)
 row['audited_later']=len(later)
 row['block_bytes']=sum(b['Bytes']for b in active)
 row['bytes_per_observed_item']=row['block_bytes']/at(end) if at(end)else None
 row['block_median_B']=med([b['Bytes']for b in active])
 row['block_rate']=len(active)/c['seconds']
 work=c['arm']=='T' and c['mode']=='work'
 row['active_work_unequal']=unequal if work else 0
 row['post_settlement_first_changed']=changed if work else None
 row['positive_pct']=100*m['positive']/N
 row['at_least_one_retry']=int(m['nonzero']>0)
 row['native_blocks']=len(x)
 row['extra_inside_max']=max([0]+[b['Extra']for b in active])
 row['event_inside_max']=max([0]+[len(b['Event']) for b in active])
 for t in (0,0.5,1,2,5,10,25):
  num=at(end+int(t*clock))
  if t:require(num==m['read_plus_'+str(t)+'s'],'deadline check')
  deadlines.append(dict(head,extension_s=t,count=num,rate_over_offer_duration=num/c['seconds'],fraction=num/N))
 for b in m['windows']:
  # Keep the actual bin read rate separate from the offered fixture rate.
  values=dict(b)
  values['read_rate']=values.pop('rate')
  windows.append(dict(head,**values))
 # Per period counts stop at the last block observed within the window.
 if c['arm']=='T':
  beneficiary=m['address_ranks'].index(0)if c['case']=='quiet'else 0
  k=m['address_ranks'][beneficiary]
  for p in m['periods']:
   inc=[i for i,ok in enumerate(p['in_window'])if ok]
   if not inc:continue
   authors=[p['authors'][i]for i in inc];n0=authors.count(beneficiary);full=len(inc)==c['period']
   # A separate check of the nominal 3:1:1:1 (or n-member) fixture against
   # admitted tasks in the *whole preceding period*, including warm-up.
   # All tasks here carry two units. The fixtures are checked in verify.py.
   prior={}
   if c['mode']in ('work','flat') and p['first']>1:
    high=p['first']-1
    length=c['period'];budget=c['budget'];n=c['n']
    a=x[high-length:high]
    require(len(a)==length and a[-1]['Height']==high,'settlement source')
    mix=[beneficiary] if c['case']=='quiet' else [0]*(n-1)+list(range(1,n))
    earned=[0]*n
    for b in a:
     for user in b['Users']:earned[m['address_ranks'][mix[user%len(mix)]]]+=1
    expected=[16+(0 if c['mode']=='flat'else 16*budget*2*t//max(budget,2*sum(earned))) for t in earned]
    require(expected==p['weight'],'previous-period tasks and next weight vector')
    prior=dict(previous_tasks=sum(earned),previous_beneficiary=earned[k],
               previous_by_address=' '.join(map(str,earned)))
   periods.append(dict(head,**prior,first=p['first'],complete=int(full),count=len(inc),beneficiary_index=beneficiary,weight_first=p['weight'][k],
                       weights=' '.join(map(str,p['weight'])),unequal=int(len(set(p['weight']))>1),
                       users=sum(p['credit'][i]for i in inc),authors=' '.join(map(str,authors)),
                       first_creator=authors[0],beneficiary_slots=n0,
                       **{'served_'+str(d):min(d,n0) for d in (4,8,12)},
                       **{'remaining_'+str(d):max(0,d-n0) for d in (4,8,12)},
                       **{'clear_'+label:([i+1 for i,a in enumerate(authors) if a==beneficiary][d-1]if n0>=d else None)
                          for label,d in (('four',4),('eight',8),('twelve',12))}))
 rec=m.get('interruption',{})
 interventions(head,z,rec,times,turns,phases)
 if rec:row["cut_voters"],row["cut_anchors"]=rejoin_records(head,z,rec,rejoins)
 row.update({'cut_'+k:v for k,v in rec.items() if not isinstance(v,(dict,list))})
 if 'start_us'in rec:
  row['cut_coverage_recount']=bool(0<=rec['start_us']<end and any(rec['start_us']<=a<rec['target_us'] for a,b,d in resp)
    and rec['unequal'] and rec['work']>0 and rec['beneficiary'] and rec['target_users']>0)
  require(row['cut_coverage_recount']==rec['coverage'],'coverage')
 detail.append(row)


def omissions(path,e,cohorts,heights):
 # Independent readout of exposure, attained deadlines and turn paths.
 if e['cell']['case']!='quiet' or not e['completed']:return
 c=e['cell'];r=load(path/e['run']);b=r['Blocks'];obs=e['quiet'];rate=c['rate'];n=c['n']
 head=dict(suite=e['suite'],group=e['group'],index=e['index'],mode=c['mode'],rate=rate)
 times={i:z['Us']for z in b if z['Us']>=0 for i in z['Users']}
 start=b[19]['Us'];stop=b[39]['Us'];end=10**6*c['seconds']
 require(n==7 and b[19]['Height']==20 and b[39]['Height']==40,'omission endpoints')
 for name,a,z in [('period',start,stop),('fixed',start,start+32000000),('injection',0,end)]:
  w=obs[name]
  if a<0 or z<=a:
   require(w is None,'exposure censoring');cohorts.append(dict(head,window=name,complete=0));continue
  # i is eligible iff a*rate <= i*10^6 < z*rate.
  ids=range((a*rate+999999)//1000000,(min(z,end)*rate+999999)//1000000)
  resp=r['Response'];lat=[times[i]-resp[i][0]for i in ids if i in times]
  scheduled=[times[i]-i*1000000//rate for i in ids if i in times];met=sum(t<=2000000 for t in scheduled)
  count=20 if name=='period'else sum(a<u['Us']<=z for u in b)
  expected=dict(begin_us=a,end_us=z,seconds=(z-a)/1e6,fully_loaded=z<=end,blocks=count,
   block_rate=round(count*1000000/(z-a),6),planned=len(ids),sent=sum(resp[i][0]>=0 for i in ids),seen=len(lat),
   within2=met,share2=round(met/len(ids),6) if ids else None,p99_ms=quantile(lat,99),plan_p99_ms=quantile(scheduled,99))
  require(w==expected,('cohort cross-check',head,name))
  desc={k:v for k,v in obs.items() if type(v)is int}
  cohorts.append(dict(head,window=name,complete=1,**w,**desc))
 addresses=[a['address']for a in json.loads(base64.b64decode(b[19]['Event']))['validators']]
 require(addresses==sorted(addresses)and len(addresses)==7,'canonical order')
 w=[64 if c['mode']=='work'else 16]+[16]*6
 priority=[0]*7
 for h,y in enumerate(obs['byheight'],21):
  u=b[h-1];path=[]
  while True:
   priority=[p+t for p,t in zip(priority,w)]
   j=min((i for i in range(n) if i not in path),key=lambda i:(-priority[i],i))
   priority[j]-=sum(w);path.append(j)
   if j>=2:break
  require(y['height']==h and y['predicted']==path and y['decision']==u['Round']and
          y['turns'][-1]==addresses.index(u['Author'])and len(y['turns'])==y['creation']+1 and
          y['read_us']==u['Us']and y['matched']==(y['creation']==y['decision']and y['turns']==path),'suppression path')
  heights.append(dict(head,**{k:(' '.join(map(str,v))if type(v)is list else v)for k,v in y.items()}))
 require(sum(z['creation']for z in obs['byheight'])==obs['failed'] and len(obs['byheight'])==20,'exposure')
def omission_pairs(cohorts):
 pairs=[]
 for (suite,g,w),rows in group(cohorts,['suite','group','window']).items():
  q={z['mode']:z for z in rows}
  if set(q)!={'work','flat'}or any(not z['complete']for z in rows):continue
  a,b=q['flat'],q['work']
  v=dict(suite=suite,group=g,window=w,rate=a['rate'],flat_index=a['index'],work_index=b['index'])
  for key in ('block_rate','p99_ms','share2','failed','affected'):
   v['flat_'+key]=a[key];v['work_'+key]=b[key]
   if a[key] is not None and b[key]is not None:v['difference_'+key]=b[key]-a[key]
  pairs.append(v)
 return pairs
def all_tables():
 cohorts=[];heights=[];trials=[];windows=[];periods=[];deadlines=[];totals=[];turns=[];phases=[];rejoins=[]
 for d in sorted((ROOT/'data').iterdir()):
  if not d.is_dir():continue
  if d.name=='queues':continue
  x=load(ROOT/'results'/(d.name+'.json'))
  require(x['campaign']==load(d/'plan.json')['suite'],'plan identity')
  for a in x['attempts']:
   recount(a,d,trials,windows,periods,deadlines,turns,phases,rejoins)
   omissions(d,a,cohorts,heights)
  totals.append(dict(label=d.name,suite=x['campaign'],kind=x['kind'],attempts=len(x['attempts']),**x['native']))
 queues=[]
 for key in ['queues']:
  x=load(ROOT/'results'/(key+'.json'))
  totals.append(dict(label=key,suite=key,kind='loopback',attempts=len(x['measurements']),**x['native']))
  for a in x['measurements']:
   queues.append(dict(suite=key,n=a['n'],group=a['group'],mode=a['mode'],assignment=a['assignment'],
                      first=a['items'][0],total=sum(a['items']),rest=sum(a['items'][1:]),
                      when_full=a['when'][0][7]if len(a['when'][0])>=8 else None,round_changes=sum(i>0 for i in a['rounds'])))
 pairs=[]
 def record(a,b,name):
  require(a['suite']==b['suite'] and a['group']==b['group']and a['rate']==b['rate']and a['seconds']==b['seconds'],'unmatched pair')
  obs=dict(suite=a['suite'],group=a['group'],label=name,rate=a['rate'],base=a['arm'],test=b['arm'],
           both_complete=int(a['completed']and b['completed']),base_index=a['index'],test_index=b['index'])
  if obs['both_complete']:
   for k in ('throughput','lag_ms_50','lag_ms_99','unseen','by_2s_pct','block_rate','block_median_B','bytes_per_observed_item',
        'at_end_acknowledged_unseen','cut_gate_to_all','cut_restored','acknowledged_unseen'):
    if k in a and k in b and a[k]!=None and b[k]!=None:obs[k+'_test_minus_base']=b[k]-a[k]
   for k in ('throughput','rate_at_0.5','rate_at_0.75','rate_at_0.875','rate_at_1'):
    if a[k]:obs[k+'_decrease_pct']=100*(a[k]-b[k])/a[k]
   for k in ('0.5','1','2','5','10','25'):
    new='read_plus_'+k+'s'
    if a[new]:obs[new+'_decrease_pct']=100*(a[new]-b[new])/a[new]
   if a['seen_in']:obs['throughput_decrease_pct']=100*(a['seen_in']-b['seen_in'])/a['seen_in']
  pairs.append(obs)
 for (label,grp),rows in group(trials,['suite','group']).items():
  arm={x['arm']:x for x in rows}
  if label=='compare':
   for k in ('stock','app','rr','history','recent','full'):
    record(arm[k],arm['work'],k+' to work')
   record(arm['stock'],arm['app'],'stock to app')
  if label=='loaded':
   for base,test in [('clean','single'),('held','joint'),('split','conflict'),('clean','conflict'),('clean','joint')]:
    record(arm[base],arm[test],base+' to '+test)
  if label in ('curve','curveplus'):
   for k in ('128','256','768','1024'):
    record(arm['stock'+k],arm['work'+k],'stock to work')
  if label=='pressure':
   for k in ('512','1024','2048','4096'):
    for a in ('stock','app'):record(arm[a+k],arm['work'+k],a+' to work')
  if label in ('quiet','quiet512','localquiet'):
   record(arm['flat'],arm['work'],'flat to work')
  if label=='absence':
   for k in ('rr','history','recent'):record(arm[k],arm['work'],k+' to work')
 legacy=[]
 prev=list(csv.DictReader((ROOT.parent/'regional/analysis/figure.csv').read_text().splitlines()))
 for rep in range(1,5):
  rows={r['arm']:int(r['by']) for r in prev if int(r['rate'])==512 and int(r['rep'])==rep}
  legacy.append(dict(rep=rep,**{a:b/24 for a,b in rows.items()},
                     **{a+'_to_T_decrease_pct':100*(rows[a]-rows['T'])/rows[a] for a in 'PAD'}))
 return {'attempts':trials,'windows':windows,'periods':periods,'followup':deadlines,'totals':totals,'pairs':pairs,'queues':queues,'previous':legacy,'turns':turns,'phases':phases,'rejoins':rejoins,'omissions':cohorts,'paths':heights,'omission_pairs':omission_pairs(cohorts)}
def main():
 p=argparse.ArgumentParser()
 p.add_argument('--output',type=Path,help='save CSV files in a new folder instead of comparing')
 opt=p.parse_args()
 tables=all_tables()
 if opt.output:opt.output.mkdir(parents=True,exist_ok=False)
 for name,rows in tables.items():
  if not rows:continue
  data=csvdata(rows)
  if opt.output:(opt.output/(name+'.csv')).write_bytes(data)
  else:require((ROOT/'tables'/(name+'.csv')).read_bytes()==data,name)
  print(name,len(rows))
if __name__=='__main__':main()

