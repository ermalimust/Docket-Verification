"""Independent v2 evidence replay. Python 3.11+ with cryptography, plus a local
build of the Go block, part-set, native vote and envelope checkers.
No connectivity, host credentials or validator private keys are used."""
from pathlib import Path
import json,base64,gzip,hashlib,struct,tempfile,subprocess,os,re,argparse,collections,itertools,math
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
def check(x,msg):
 if not x:raise ValueError(msg)
def enc(x):return json.dumps(x,separators=(',',':')).encode()
def read(p):
 if p.suffix=='.gz':
  with gzip.open(p)as f:return json.load(f)
 return json.loads(p.read_bytes())
def lines(f):return list(map(json.loads,f.read_bytes().splitlines()))
def sha(b):return hashlib.sha256(b).hexdigest().upper()
def digest(f):
 with f.open('rb')as inp:return hashlib.file_digest(inp,'sha256').hexdigest()
def U(x):return base64.b64decode(x,validate=True)
def B(x):return base64.b64encode(x).decode()
def key(s):return Ed25519PublicKey.from_public_bytes(U(s))
def H(domain,x):return sha(('docket-period-v3-r16/'+domain+'\0').encode()+enc(x))
def native(x,domain='block-id'):
 if not x['hash']:return H(domain,dict(part_set_header={}))
 return H(domain,dict(hash=B(bytes.fromhex(x['hash'])),part_set_header=dict(total=x['parts']['total'],hash=B(bytes.fromhex(x['parts']['hash'])))))
def ident(b):return dict(hash=b['Hash'],parts=b['Parts'])
def fixture(p):
 a=read(p);g=json.loads(U(a['Genesis']));v=g['validators'];m=[q['address']for q in v]
 check(len(set(m))==len(m) in [4,7,16] and all(int(q['power'])==1 for q in v),'fixed membership')
 for q in v:check(sha(U(q['pub_key']['value']))[:40]==q['address'],'genesis identity')
 check(m[0]==max(m) and m[(a['rep']-1)%3+1]==sorted(m)[1],'assignment')
 sub=a['subjects'];check(sub in (m[:1]*(len(m)-1)+m[1:],[min(m)]),'work assignment')
 cfg=a['policy'];pub=key(cfg['public_key_base64'])
 check(cfg['schema']=='accuchain-artifact-policy-config-1' and cfg['replay_domain']=='release-artifact-verification'
       and cfg['policy_id']=='software-artifact-integrity-v1' and cfg['verifier_version']=='sha256-chunk-merkle-v1','policy')
 pairs=[];who=[]
 for i,raw in enumerate(a['Inputs']):
  tx=U(raw);c=json.loads(tx);check(enc(c)==tx and len(tx)==727,'claim encoding')
  sig=U(c.pop('signature'));body=enc(c);pub.verify(sig,body)
  art=('Artifact for the local application benchmark %012d\n'%i+'X'*54).encode()
  def leaf(b):return hashlib.sha256(b'\x00'+b).digest()
  task=dict(task_id=f'job-{i:09d}',artifact_sha256=sha(art),chunk_size=64,chunk_count=2,
    merkle_root=sha(b'\1'+leaf(art[:64])+leaf(art[64:])),verifier_version=cfg['verifier_version'])
  obj=sha(b'accuchain-artifact-commitment-v1\0'+enc(dict(domain=cfg['replay_domain'],policy_id=cfg['policy_id'],task=task)))
  check(c==dict(schema='accuchain-artifact-work-claim-1',subject=sub[i%len(sub)],policy_id=cfg['policy_id'],replay_domain=cfg['replay_domain'],
              task=task,amount=2,source_height=1,expiry_height=1000000,nonce=f'run-{i:09d}',commitment=obj),'task and units')
  pairs.append([sha(b'accuchain-exact-work-id-v1\0'+body),sha(('\0'.join(['accuchain-semantic-nullifier-v1',cfg['policy_id'],cfg['replay_domain'],obj])).encode())])
  who.append(c['subject'])
 for q in zip(*pairs):check(len(set(q))==len(pairs),'fixture uniqueness')
 return a,g,m,pairs,who
def start(cfg,ids,rules,c,chain):
 addrs=sorted(ids)
 if rules:
  check(list(q['Address']for q in rules['Members'])==addrs and len({q['Key']for q in rules['Members']})==len(ids) and
     all(q['Power']==1 and len(U(q['Key']))==32 for q in rules['Members']),'rules')
  check(rules['Version']=='docket-period-v3-r16' and rules['Chain']==chain and rules['Period']==c['period'] and
        rules['Budget']==c['budget'] and rules['Mode']==c['mode'],'epoch')
 s=dict(schema='docket-period-state-3-r16',height=0,baseline=1,cap=c['budget'] if rules else 3,policy_id=cfg['policy_id'],
        policy_key=U(cfg['public_key_base64']).hex().upper(),replay_domain=cfg['replay_domain'],verifier_version=cfg['verifier_version'],
        proposer=addrs[0],validators=[dict(address=v,work=0,weight=16,priority=0) for v in addrs],
        period=c['period'] if rules else 20,selection=c['mode'] if rules else 'stock',history=H('empty',cfg),batch=H('batch',[]),added=0,total=0)
 if rules:s.update(journal_epoch=H('epoch',rules))
 return s
def rows(vs):return [dict(Address=x['address'],Weight=x['weight'],Priority=x['priority']) for x in vs]
def choose(vs,t=0,apply=False):
 # Direct step-by-step, including complete cycles. No cycle shortcut here.
 check(0<=t<=100000,'unexpected round in experimental record')
 z=[x['priority']for x in vs];W=sum(x['weight'] for x in vs);ex=set();turns=[]
 for _ in range(t+1):
  if len(ex)==len(vs):ex.clear()
  z=[v+x['weight'] for v,x in zip(z,vs)]
  i=max((k for k in range(len(z)) if k not in ex),key=z.__getitem__)
  ex.add(i);z[i]-=W;turns.append(vs[i]['address'])
 check(sum(z)==0,'priority conservation')
 if apply:
  for x,v in zip(vs,z):x['priority']=v
 return turns


def finish(s,author,miss,signers):
 v=s['validators'];n=len(v);h=s['height'];mode=s['selection'];c=s['cap']
 if h%s['period']==0:
  total=sum(y['work'] for y in v)
  for y in v:y.update(weight=16+(0 if mode=='flat' else 16*c*y['work']//max(c,total)),priority=0,work=0)
  check(sum(y['weight']-16 for y in v)<=16*c,'budget')
 if mode in ['history','rr']:
  a=sorted(set(signers)-{author})if mode=='history'else[]
  start=([x['address']for x in v].index(a[h%len(a)]) if a else h%n)
  for i,x in enumerate(v):x.update(weight=16,priority=16*(n-1-2*((i-start)%n)))
 if mode=='recent':
  win=s['activity']=(s.get('activity',[])+[[author,miss,','.join(sorted(signers))]])[-8:]
  # Canonical state order is the Go field order.
  s['journal_epoch']=s.pop('journal_epoch')
  for x in v:
   name=x['address'];good=sum(u==name for u,_,_ in win);bad=sum(u==name for _,u,_ in win)
   active=any(name in y.split(',')for _,_,y in win)
   x['weight']=16 if bad>good else 64 if good or active else 32
 s['proposer']=choose(v)[0]
def schedule(a,g,ids,pairs,who,r,local_queue=False):
 width=len(a['Inputs']) if local_queue else len(r['Response'])
 c=r['cell'];meta=r['meta'];rules=meta['rules'];arm=c['arm']
 check((arm=='T')==bool(rules) and len(ids)==c['n'] and c['rep']==a['rep'],'arm')
 s=start(a['policy'],ids,rules,c,g['chain_id']) if arm!='P' else None
 previous=bytes.fromhex(sha(enc(s))) if s else b''
 last=dict(hash='',parts=dict(total=0,hash=''))
 used=set();full=[];trail=[]
 for h,b in enumerate(r['Blocks'],1):
  check(h==b['Height'] and 1<=h<=10**6,'height sequence')
  hdr=b['Wire']['header'];parent=b['Wire']['last_commit']
  check(hdr['proposer_address']==b['Author'] and hdr['chain_id']==g['chain_id'] and int(hdr['height'])==h and not b['Wire']['data']['txs'],'header')
  check(hdr['last_block_id']==last and parent['block_id']==last and hdr['app_hash']==previous.hex().upper(),'ancestry')
  us=b['Users'];check(all(0<=i<width for i in us) and len(us)==len(set(us)) and not used.intersection(us),'duplicate transaction or foreign input')
  used.update(us)
  check(bool(b['Path'])==(arm=='T') and bool(b['Marker'])==bool(b['Event'])==(arm!='P'),'metadata')
  sched={'h':h,'us':b['Us'],'author':b['Author'],'round':b['Round'],'num':len(us),'size':b['Bytes'],'event':len(b['Event']),'extra':b['Extra']}
  if not s:
   acc=hashlib.sha256(previous+struct.pack('>Q',h))
   for i in us:
    raw=U(a['Inputs'][i]);acc.update(struct.pack('>Q',len(raw))+raw)
   previous=acc.digest()
  else:
   vs=s['validators'];vsmap={x['address']:x for x in vs}
   sched.update(weights=[x['weight']for x in vs],due=s['proposer'],prior=s['total'])
   miss=''
   if rules:
    p=json.loads(U(b['Path']))
    base=dict(Version=rules['Version'],Chain=g['chain_id'],Epoch=s['journal_epoch'],Height=h,
              Previous=native(last,'previous'),PreState=previous.hex().upper(),Schedule=H('rows',rows(vs)))
    born=p['Round']
    check(0<=born<=b['Round'] and enc(dict(Base=base,Round=born))==U(b['Path']),'round tag')
    turns=choose(vs,born,True)
    check(turns[-1]==b['Author'] and turns[0]==s['proposer'],'debit')
    sched.update(born=born,turns=turns,base=base)
    if born:miss=s['proposer']
   for i in us:vsmap[who[i]]['work']+=2
   s['height']=h
   signers=[x['validator_address']for x in parent['signatures'] if x['block_id_flag']==2]
   finish(s,b['Author'],miss,signers)
   ks=[pairs[i] for i in us];s['batch']=H('batch',ks);s['added']=len(ks);s['total']+=len(ks)
   s['history']=H('journal',[s['history'],str(h),s['batch']])
   if enc(s)!=U(b['Event']):
    want=json.loads(U(b['Event']))
    raise ValueError(('event',h,[k for k,v in s.items() if want.get(k)!=v]))
   previous=hashlib.sha256(enc(s)).digest()
   mark=dict(schema='accuchain-cometbft-proposal-commitment-1',height=h,app_hash=previous.hex().upper())
   check(enc(mark)==U(b['Marker']),'app commitment')
  if c['verbose']:
   full.extend(ks);huge=B(enc(full))
   check(len(huge)==b['Extra'] and sha(huge.encode()).lower()==b['ExtraDigest'],'diagnostic event')
  else:check(not b['Extra'] and not b['ExtraDigest'],'extra event')
  check(previous==U(b['App']),'application digest')
  last=ident(b);trail.append(sched)
 stop=len(trail);target=min(stop,meta['target']);a0=r['Blocks'][-1]
 check(stop>(0 if local_queue else r['First']) and meta['target']==c['period']+1 and meta['mesh']==len(ids)*(len(ids)-1),'endpoint')
 check(sorted(u[0]for u in r['Peers'])==list(range(len(ids))),'peer coverage')
 for ref in r['Peers']:
  check(ref[1:]==[target,r['Blocks'][target-1]['Hash'],stop,a0['Hash'],a0['App'],previous.hex().upper(),[[x,1]for x in sorted(ids)]],'replica commitment')
 return trail


def sender(a,r):
 c=r['cell'];m=r['meta'];N=c['rate']*c['seconds'];res=r['Response'];blocks=r['Blocks']
 check(0<N==len(res)<=len(a['Inputs']) and r['Digest']==sha(b''.join(map(U,a['Inputs'][:N]))).lower(),'sent content')
 lo=r['First'];hi=r['LastSeen'];cut=10**6*(c['seconds']+25)
 check(r['Lanes']==32 and r['DrainSeconds']==25 and r['EndUs']>=10**6*c['seconds'] and 6<=lo<hi<=len(blocks),'horizon')
 check(m['launcher_us']<=r['StartUnixUs']<m['done_us'],'relative clocks')
 if c['trace']:check(lo==6 and m['sync_us']==r['StartUnixUs'],'timing alignment')
 seen={};prev=0
 for z in blocks:
  t=z['Us'];check((t>=0)==(lo<z['Height']<=hi),'observed interval')
  if t<0:
   if z['Height']<=lo:check(not z['Users'],'warmup work')
   continue
  check(prev<=t<=cut,'poll timestamp');prev=t
  for j in z['Users']:
   check(j not in seen and 0<=res[j][0]<=t and res[j][2] in (0,-1),'inclusion timing')
   seen[j]=t
 for j,(sent,ack,code)in enumerate(res):
  if code==-3:check(sent==ack==-1,'unsent')
  else:check(j*1000000//c['rate']<=sent<1000000*c['seconds'] and sent<=ack and code>=-2,'response timing')
 ss={k:r[k] for k in ['First','StartUnixUs','Response','Blocks','PollErrors','EndUs','Digest','Lanes','DrainSeconds']}
 ss['Blocks']=[{k:z[k] for k in ['Height','Us','Hash','Author','Users','Path','Marker']}for z in blocks[lo:hi]]
 check(sha(enc(ss)).lower()==m['snapshot'],'raw sender SHA-256')
 return seen
def native_trace(a,g,r,bins):
 if not r['cell']['trace']:return {}
 with tempfile.TemporaryDirectory() as t:
  f=Path(t)/'row.json.gz'
  data=dict(Genesis=g['validators'],Rules=r['meta']['rules'],Blocks=[],Commits=[],States=['']*len(r['Blocks']),Events=r['meta']['events'])
  for b in r['Blocks']:
   block=dict(b['Wire']);block['data']=dict(txs=[b['Path']]+[a['Inputs'][i]for i in b['Users']]+[b['Marker']])
   data['Blocks'].append(dict(block_id=ident(b),block=block))
   data['Commits'].append(dict(height=str(b['Height']),round=b['Round'],block_id=ident(b),signatures=b['Signatures']))
  f.write_bytes(gzip.compress(enc(data),compresslevel=1))
  stats=program(bins,'audit',t)
  check(stats['commits']==len(data['Blocks']) and stats['votes']>=len(data['Blocks']) and stats['envelopes']>=len(data['Blocks']),'trace coverage')
  return stats
def program(bins,name,folder):
 exe=bins/(name+('.exe' if os.name=='nt' else ''))
 return json.loads(subprocess.check_output([str(exe.resolve()),str(folder)],timeout=600))


def timeline(r):
 # Warm-up "held" is logged before reset of the controller's relative clock.
 # Ignore it. All succeeding observations are on the load host, in microseconds.
 m=r['meta'];offset=r['StartUnixUs']-m['launcher_us']
 actions=[dict(a,at=a['us']-offset)for a in m['actions']if not (a['action']=='held' and a['gate']=='freeze')]
 check(all(a['us']<=b['us'] for a,b in zip(actions,actions[1:])),'monotonic controller')
 return actions
def later_anchor(i,owner,after,blocks,trail,locked,t,m,choice,q):
  # Distinct outcome, not a same-height reconstruction. This diagnostic
  # was added after the original same-height checker stopped on late
  # restarts at n=7 and 16. It requires the quorum to have advanced first.
  actions=m['actions']
  starts=[a for a in actions if a['action']=='app-start-request']
  ahead=[a for a in actions if a['action']=='q-ahead']
  check(len(starts)==2 and len(ahead)==1 and starts[0]['who']==choice[:q] and starts[1]['who']==choice[q:] and
        i in starts[1]['who'] and starts[0]['us']<ahead[0]['us']<=starts[1]['us'] and
        min(ahead[0]['heights'].values())>=t,'late restart order')
  check(locked==ident(blocks[t-1]),'original signed value not committed')
  check([e['event'] for e in after[:3]]==['base','anchored','barrier-open'],'no higher recovery anchor')
  begin,anchor,gate=after[:3];h=anchor['h'];first=h+1
  check(t<=h<len(blocks) and begin['h']==gate['h']==first and gate['r']==0,'higher open height')
  check(anchor['data']==native(ident(blocks[h-1]))and anchor['r']==blocks[h-1]['Round'],'different predecessor')
  previous=json.loads(U(blocks[h-1]['Event']))
  check(begin['data']==dict(Config=m['rules'],Base=trail[first-1]['base'],Rows=rows(previous['validators'])),
        'higher re-entry context')
  view=gate['data']['view']
  check(gate['data']['covered']==0 and view['Height']==first and view['Round']==0 and view['Kind']=='restored'
      and view['LockRound']==view['ValidRound']==-1 and not view['Lock']and not view['Valid']
      and view['Proposer']==previous['proposer'],'higher barrier state')
  signed=[e for e in after if e['event'] in ('signed','envelope')]
  check(signed and min(e['h']for e in signed)>=first and signed[0]['h']==first and
        not any(e['h']==t and e['event']=='resume-vote'for e in after),'unexpected old-height signature')
  check(signed[0]['event']=='signed'and signed[0]['data']['validator_address']==owner,'identity on return')
  seen=None
  for b in blocks[h:]:
   sig=next((s for s in b['Signatures']if s['block_id_flag']==2 and s['validator_address']==owner),None)
   if sig:
    check(any(e['event']=='signed'and e['h']==b['Height']and e['r']==b['Round']and e['data']['type']==2
              and e['data']['block_id']==ident(b)and e['data']['signature']==sig['signature']for e in signed),
           'no matching later signed commit')
    seen=b['Height']
    break
  check(seen is not None,'no later participation in verified commits')
  return dict(index=i,anchor=h,first=first,first_nil=not signed[0]['data']['block_id']['hash'],participation=seen)


def trace(g,ids,r,trail):
 m=r['meta'];c=r['cell'];case=c['case'];n=len(ids);q=n*2//3+1
 if not c['trace']:
  check(not m['cuts'] and not any(m['events']),'unexpected lab instrumentation')
  return {}
 t=m['target'];check(t<=len(trail),'no target coverage')
 blocks=r['Blocks'];target=blocks[t-1]
 allv=m['events'];votes={};passed=0;caught=[]
 for i,events in enumerate(allv):
  a=ids[i]
  for e in events:
   if not 1<=e['h']<=len(blocks):continue
   h=e['h'];d=e['data']
   if e['event']=='signed':
    slot=(i,h,e['r'],d['type'])
    check(slot not in votes or votes[slot]==d,'conflicting signed event')
    votes[slot]=d
   if e['event']=='applied':
    check(d==U(blocks[h-1]['App']).hex().upper(),'trace app mismatch')
 def signers(h,k,bid,typ=1):
  return [i for i in range(n) if votes.get((i,h,k,typ),{}).get('block_id')==bid]
 choice=m['order']
 check(choice==[0]+[ids.index(x)for x in sorted(ids)[:-1]],'preassigned order')
 A,B0,C,D=choice[:4];cut=set(map(int,m['cuts']))
 check(cut==({C}if case in ('single','conflict')else set(range(n)) if case=='joint' else set()),'interruption scope')
 for i in sorted(cut):
  info=m['cuts'][str(i)];owner=ids[i];seal=info['guard'];head=seal['Head'];entry=head['Entries'][-1];pv=info['pv'];ev=allv[i]
  check(info['exit'] in ([-9,-9],[1,1]) and re.fullmatch('[a-f0-9]{64}',info['wal']),'process stop')
  check(enc(info['head'])==U(blocks[t-2]['Event']) and head['Epoch']==H('epoch',m['rules']) and head['Owner']==owner and head['Height']==t
        and head['Base']==trail[t-1]['base'],'recovery base')
  vk=next(v['Key'] for v in m['rules']['Members']if v['Address']==owner)
  key(vk).verify(U(seal['Signature']),bytes.fromhex(H('sealed-intents',head)))
  check((int(pv['height']),pv['round'],pv['step'])==(t,0,3) and U(entry['Sign'])==bytes.fromhex(pv['signbytes']),'native FilePV sign bytes')
  key(g['validators'][i]['pub_key']['value']).verify(U(pv['signature']),bytes.fromhex(pv['signbytes']))
  pre=ev[info['event_count']-1]
  check(pre['event']=='signed'and pre['h']==t and pre['r']==0 and pre['data']['type']==2 and pre['data']['signature']==pv['signature'],'cut position')
  bid=pre['data']['block_id'];block=native(bid)
  check(bool(bid['hash']) and len(signers(t,0,bid))>=q and entry['Kind']=='vote' and entry['Step']==3 and entry['Round']==entry['LockRound']==0
       and entry['Block']==entry['Lock']==block,'nonempty signed lock and distinct prevote quorum')
  after=ev[info['event_count']:]
  check(after and after[0]['event']=='base','missing startup')
  if after[0]['h']>t:
   check(case=='joint'and i not in choice[:q],'quorum voter did not reproduce its outstanding precommit')
   caught.append(later_anchor(i,owner,after,blocks,trail,bid,t,m,choice,q))
   continue
  check(next((x for x in after if x['event'] in ('signed','envelope')),None)==pre,'wrong first signed action')
  rest=[x for x in after if x['h']==t]
  speak=next(j for j,x in enumerate(rest) if x['event']in ('signed','envelope'))
  recon=[x['data'] for x in rest[:speak] if x['event']=='reconstructed']
  doors=[(k,x['data'])for k,x in enumerate(rest[:speak]) if x['event']=='barrier-open']
  resume=[(k,x['data'])for k,x in enumerate(rest[:speak]) if x['event']=='resume-vote']
  check(recon==head['Entries'] and len(doors)==len(resume)==1 and doors[0][0]<resume[0][0] and resume[0][1]==entry and
        doors[0][1]['covered']==len(recon) and doors[0][1]['view']['Lock']==block and doors[0][1]['view']['LockRound']==0,'barrier')
  check(rest[speak]==pre,'retransmitted vote mismatch')
  passed+=1
 actions=timeline(r)
 def at(action):return [x['at'] for x in actions if x['action']==action]
 spot=trail[t-1];active=len(set(spot['weights']))>1
 result=dict(restored=passed,unequal=active,beneficiary=spot['due']==ids[0],work=spot['prior'],target_users=len(target['Users']),
             birth=spot['born'],decided=spot['round'],observed_us=spot['us'])
 check(passed+len(caught)==len(cut),'cut accounting')
 if caught:result.update(later_anchor=caught)
 if cut or case in ('held','split'):
  hold=next(z['at'] for z in actions if z.get('gate')=='signed-unsent' and z['action']=='held')
  end=at('target-all')[0]
  start=at('request-stop')[0] if cut else at('hold-start')[0]
  result.update(hold_us=hold,start_us=start,target_us=end,under_load=(0<=start<c['seconds']*10**6),
                during=sum(start<=v[0]<end for v in r['Response']),gate_to_all=end-hold)
  if cut:
   stopped=at('stopped')[-1];launch=at('app-start-request')[0]
   check(launch-stopped>=1999000 and at('resume-seen')[0]>launch,'interruption dwell')
   result.update(dwell=launch-stopped,replay=at('resume-seen')[0]-launch,restart_to_all=end-launch,
       during_down=sum(stopped<=v[0]<launch for v in r['Response']))
   if case=='joint':
    z=next(a for a in actions if a['action']=='q-ahead')
    check(z['at']<=at('app-start-request')[1] and sorted(map(int,z['heights']))==sorted(choice[:q]) and min(z['heights'].values())>=t,'quorum before stragglers')
    result.update(restart_to_q=z['at']-launch)
  locked=votes[A,t,0,2]['block_id']
  check(locked['hash']and len(signers(t,0,locked))>=q,'no initial quorum')
  result.update(same=ident(target)==locked)
  if case in ('split','conflict'):
   other=votes[B0,t,1,1]['block_id'];mine=votes[C,t,1,1]['block_id']
   result.update(contested=bool(other['hash']and other!=locked),retained=mine==locked,
                 competing_votes=len(signers(t,1,other)),lock_votes=len(signers(t,0,locked,2)))
 return result


def campaign(folder,bins,release):
 from metrics import stats
 sysname='windows-amd64' if os.name=='nt' else 'linux-amd64'
 for exe in ['audit','blocks']:
  k=exe+('.exe'if os.name=='nt' else'')
  check(digest(bins/k)==release['expected'][sysname]['files'][k],'independent verifier executable')
 plan=read(folder/'plan.json');label=plan['suite'];mode=plan['mode']
 completed=read(folder/'verified.json');d=read(folder/'deployment.json')
 regional=mode=='five-host-ssh';check(regional or mode=='loopback','local or WAN')
 check(len(d['workers'])==4 and d['validated'] and d['mode']==mode,'deployment')
 if regional:
  check(all(worker=={'cpu':4,'os':'linux'}for worker in d['workers']),'host model')
  check(plan['binaries']['platform']=='linux-amd64'and plan['binaries']['files']=={k[4:]:v for k,v in release['components'].items() if k.startswith('bin/') and not k.endswith('.json')},'deployed binaries')
 else:
  # The post-processing block verifier changed its start height after the
  # diagnostic trials. It was never loaded in any measured process.
  platform=plan['binaries']['platform']
  for k,h in plan['binaries']['files'].items():
   check(h==release['expected'][platform]['files'][k],'loopback binaries')
 check(plan['drivers']=={k:h for k,h in release['components'].items()if k.endswith('.py')},'runner identity')
 import sys
 sys.path.insert(0,str(Path(__file__).resolve().parent/'harness'))
 try:
  import design
  if label in ('curve','curveplus'):
   import curve
   check(digest(Path(curve.__file__))=='0d0891b97e00b97b279e82d5ba69e9757086b0ed2fc1264c4615ae2e741e9d92','extension order identity')
   check(curve.order(label)==plan['plan'],'additional order')
  elif label=='pressure':
   import pressure
   check(not regional and digest(Path(pressure.__file__))=='dd258907ef9afc3022b60861f864ce13f04b644797038dc556a035469cfdee03','local pressure order identity')
   check(pressure.order(label)==plan['plan'],'pressure design')
  else:check(design.jobs(label)==plan['plan'],'published order')
 finally:sys.path.pop(0)
 decisions=[(i,j,c)for i,group in enumerate(plan['plan'],1)for j,c in enumerate(group,1)]
 a=lines(folder/'started.ndjson');b=lines(folder/'runs.ndjson')
 check(len(a)==len(b)==len(decisions)==completed['cells']and completed['suite']==label and completed['mode']==mode,'accounting')
 files={'verified.json','deployment.json','started.ndjson','runs.ndjson','plan.json'}
 detail=[];group=0
 for n,((i,j,c),s,t) in enumerate(zip(decisions,a,b),1):
  name=f'{i}-{j}-{c["tag"]or c["case"]}.json.gz'
  check(s['index']==n and s['group']==i and s['file']==name and s['cell']==c and all(t[k]==v for k,v in s.items()),'run order')
  if group!=i:
   p=folder/f'input-{i}.json.gz';files.add(p.name)
   got=digest(p);prepared=fixture(p);group=i
   check(len(prepared[0]['Inputs'])==max(x['rate']*x['seconds'] for x in plan['plan'][i-1]),'fixture size')
  check(got==s['fixture'],'fixture file hash')
  result=dict(suite=label,index=n,group=i,run=t['file'],cell=c,completed=t['status']=='ok')
  if result['completed']:
   p=folder/name;files.add(name)
   check(digest(p)==t['sha256'],'run file hash')
   r=read(p)
   check(r['cell']==c,'protocol configuration')
   a0,g,ids,_,_=prepared
   check(a0['subjects']==([min(ids)]if c['case']=='quiet'else ids[:1]*(len(ids)-1)+ids[1:]),'assigned work')
   check(plan['timeouts']==r['meta']['timeouts']==dict(timeout_propose='3s',timeout_prevote='1s',timeout_precommit='1s',
     timeout_propose_delta='500ms',timeout_prevote_delta='500ms',timeout_precommit_delta='500ms',timeout_commit='100ms',skip_timeout_commit=False),'runtime timeouts')
   seen=sender(a0,r)
   tr=schedule(*prepared,r)
   check(len(seen)==t['observed'] and len(tr)==t['blocks'],'stored counts')
   rec=trace(g,ids,r,tr)
   native=native_trace(a0,g,r,bins)
   result.update(metrics=stats(r,ids,seen,tr,rec),go=native)
   if c['case']=='quiet':
    from quiet import evaluate
    result['quiet']=evaluate(r,ids,tr,seen)
  else:
   check(t['status']=='failed','unknown failure record')
   result.update(reason=t['reason'],line=t['line'])
   if 'partial'in t:
    p=folder/('partial-'+name);files.add(p.name);check(digest(p)==t['partial'],'partial trace')
  detail.append(result);print(label,n,name,'checked' if result['completed'] else 'incomplete',flush=True)
 check(files=={p.name for p in folder.iterdir()},'unexpected or missing files')
 valid=sum(q['completed'] for q in detail)
 check(completed['captured']==valid and completed['failed']==len(detail)-valid,'denominator')
 native=program(bins,'blocks',folder) if valid else dict(runs=0,blocks=0,commit_signatures=0)
 check(native['runs']==valid and native['blocks']==sum(q['metrics']['verified_height'] for q in detail if q['completed']),'native replay extent')
 return dict(campaign=label,kind=mode,native=native,attempts=detail)
def main():
 p=argparse.ArgumentParser();p.add_argument('run',type=Path);p.add_argument('bin',type=Path)
 p.add_argument('--record',type=Path);p.add_argument('--compare',type=Path)
 a=p.parse_args()
 manifest=Path(__file__).resolve().parent/'release.json'
 got=campaign(a.run.resolve(),a.bin.resolve(),read(manifest))
 if a.record:
  with a.record.open('x',encoding='utf8',newline='\n')as f:json.dump(got,f,separators=(',',':'));f.write('\n')
 if a.compare:check(got==read(a.compare),'computed metrics not reproduced')
 print(got['campaign'],got['native'],'verified')
if __name__=='__main__':main()

