"""Application and proposer replay from precision/verify.py for the five surviving peers."""
from verify import *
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
 check(stop>(0 if local_queue else r['First']) and meta['target']==c['period']+1 and meta['mesh'] in (None,42),'endpoint')
 check(sorted(u[0]for u in r['Peers'])==sorted(meta['live']),'surviving peer coverage')
 for ref in r['Peers']:
  check(ref[1:]==[target,r['Blocks'][target-1]['Hash'],stop,a0['Hash'],a0['App'],previous.hex().upper(),[[x,1]for x in sorted(ids)]],'replica commitment')
 return trail


