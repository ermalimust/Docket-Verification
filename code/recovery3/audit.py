"""Offline semantic audit, independent of the Go scheduler and live processes.
Python >=3.10 and cryptography. Use the native Go audit as well for block and
vote wire encoding, validator addresses, part sets and native commit powers.
"""
from pathlib import Path
from collections import Counter
from copy import deepcopy
from functools import lru_cache
import argparse,base64,csv,gzip,hashlib,json,sys,subprocess
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
def need(v,s):
    if not v:raise ValueError(s)
def enc(x):return json.dumps(x,separators=(',',':'),ensure_ascii=False).encode()
def b64(x):return base64.b64decode(x,validate=True)
def B(x):return base64.b64encode(bytes.fromhex(x)).decode()
def sha(x):return hashlib.sha256(x).hexdigest().upper()
def H(domain,x):return sha(('docket-timeout-v1/'+domain+'\0').encode()+enc(x))
@lru_cache(maxsize=4096)
def signature(key,sig,message):
    Ed25519PublicKey.from_public_bytes(key).verify(b64(sig),message)
    return True
def native_id(x,domain='block-id'):
    if not x['hash']:return H(domain,dict(part_set_header={}))
    return H(domain,dict(hash=B(x['hash']),part_set_header=dict(total=x['parts']['total'],hash=B(x['parts']['hash']))))
def choose(rows,exclude):
    for x in rows:x['Priority']+=x['Weight']
    target=min((x for x in rows if x['Address'] not in exclude),key=lambda x:(-x['Priority'],x['Address']))
    target['Priority']-=sum(x['Weight'] for x in rows)
    return target['Address']
def replay(base,rows,packet,keys):
    n=len(keys);q=n*2//3+1
    need(packet['Base']==base and type(packet['Path'])==list and len(packet['Path'])<=128,'context/limit')
    rows=deepcopy(rows);excluded=set();digests=[];leaders=[];rounds=[]
    for r in range(len(packet['Path'])+1):
        if len(excluded)==n:excluded=set()
        a=choose(rows,excluded);leaders.append(a)
        body=dict(Base=base,Round=r,Cycle=r//n,Slot=r%n,Proposer=a,Reason='precommit-wait-elapsed',Prefix=H('prefix',digests))
        rounds.append(body)
        if r==len(packet['Path']):break
        c=packet['Path'][r];v=c['Votes'];who=[s['Signer'] for s in v]
        need(c['Body']==body and who==sorted(set(who)) and q<=len(v)<=n,'broken certificate')
        digests.append(H('timeout',body))
        for share in v:signature(keys[share['Signer']],share['Signature'],bytes.fromhex(digests[-1]))
        excluded.add(a)
    return rows,leaders,rounds
def claim(s,tx,h):
    t=json.loads(tx);sig=t.pop('signature')
    need(t['policy_id']==s['policy_id'] and t['replay_domain']==s['replay_domain'] and t['schema']=='accuchain-artifact-work-claim-1','claim domain')
    body=enc(t);signature(bytes.fromhex(s['policy_key']),sig,body)
    a=sha(b'accuchain-artifact-commitment-v1\0'+enc(dict(domain=s['replay_domain'],policy_id=s['policy_id'],task=t['task'])))
    need(t['source_height']<=h<=t['expiry_height'] and a==t['commitment'] and t['task']['verifier_version']==s['verifier_version'] and t['amount']==min(16,t['task']['chunk_count'])>0,'admission')
    exact=sha(b'accuchain-exact-work-id-v1\0'+body)
    null=sha(('\0'.join(['accuchain-semantic-nullifier-v1',s['policy_id'],s['replay_domain'],a])).encode())
    need(exact not in s['accepted_ids'] and null not in s['nullifiers'],'replay')
    s['accepted_ids']=sorted(s['accepted_ids']+[exact]);s['nullifiers']=sorted(s['nullifiers']+[null])
    row=next(x for x in s['validators'] if x['address']==t['subject'])
    row['work']+=t['amount'];row['weight']=1+min(64,row['work'])
def projection(s):return [dict(Address=v['address'],Weight=v['weight'],Priority=v['priority']) for v in s['validators']]
def data_events(trace,name,h=5):return [e for e in trace if e['event']==name and e['h']==h]
def audit(path):
    x=json.loads(gzip.decompress(path.read_bytes()));n=x['n'];case=x['case'];q=n*2//3+1
    index=x['target'];events=x['events'];target=events[index]
    cfg=x['rules'];members=cfg['Members'];epoch=H('epoch',cfg)
    keys={m['Address']:b64(m['Key']) for m in members}
    native={m['address']:b64(m['pub_key']['value']) for m in x['genesis']}
    need(n in [4,7] and len(events)==len(x['roots'])==len(x['tips'])==len(members)==len(set(keys.values()))==n and list(keys)==sorted(native),'dimensions')
    need({m['Power'] for m in members}=={1} and {int(m['power']) for m in x['genesis']}=={1} and not set(native.values()).intersection(keys.values()),'authority')
    roots=[sha(s.encode()) for s in x['states']];ids=[b['block_id']['hash'] for b in x['blocks']]
    recovery=[a for a in x['actions'] if a['action']=='entered']
    votes=[a for a in x['actions'] if a['action']=='voted']
    length=max(9,votes[0]['height']+1) if votes else 9
    if case=='rolling':length=x['rolling'][-1]['voted']+2
    need(len(x['commits'])==len(ids)==len(roots)==length and x['tips']==[ids]*n and x['roots']==[roots]*n,'peer disagreement')
    prev=json.loads(x['states'][0]);prev.update(height=0,proposer='',accepted_ids=[],nullifiers=[],timeout_epoch=epoch)
    prev['validators']=[dict(address=a,work=0,weight=1,priority=0) for a in keys]
    # At least nine heights per run. Derive the genesis AppHash first, then check every transition.
    bases={};choices={};paths={};work=0;creation=0;failures=0;bytes5=0;settled={}
    for h,b in enumerate(x['blocks'],1):
        c=x['commits'][h-1]
        need(c['block_id']==b['block_id'] and int(c['height'])==h,'commit index')
        txs=[b64(t) for t in b['block']['data']['txs']];header=b['block']['header'];packet=json.loads(txs[0])
        if h>1:need(header['last_block_id']==x['blocks'][h-2]['block_id'],'parent')
        frozen=projection(prev);pre=sha(enc(prev))
        need(header['chain_id']==cfg['Chain'] and header['app_hash']==pre and int(header['height'])==h,'prestate')
        base=dict(Version='docket-timeout-v1',Chain=cfg['Chain'],Epoch=epoch,Height=h,Previous=native_id(header['last_block_id'],'previous'),PreState=pre,Schedule=H('rows',frozen))
        bases[h]=base;paths[h]=(frozen,packet);settled[h]=native_id(b['block_id'])
        nextrows,leaders,bodies=replay(base,frozen,packet,keys)
        need(enc(packet)==txs[0] and leaders[-1]==header['proposer_address'] and len(packet['Path'])<=int(c['round']),'creation author')
        failures+=len(packet['Path'])
        if h==5:creation=len(packet['Path']);bytes5=len(txs[0])
        for row,s in zip(prev['validators'],nextrows,strict=True):row['priority']=s['Priority']
        prev['height']=h
        for tx in txs[1:-1]:claim(prev,tx,h);work+=1
        prev['proposer']=choose(projection(prev),set())
        need(enc(prev)==x['states'][h-1].encode() and sum(v['priority'] for v in prev['validators'])==0,'poststate')
        need(txs[-1]==enc(dict(schema='accuchain-cometbft-proposal-commitment-1',height=h,app_hash=roots[h-1])),'marker')
    need(work==(7 if case=='weighted' else 0),'wrong accepted claim count')
    highest=0;distinct={};native_votes=0;adv=0;alts={};intent_signatures={};round5=0
    # Verify every live signed native payload and every installed path,
    # even if an older value settles. Detect conflicting H/R/S repeats.
    for i,seq in enumerate(events):
        own=x['genesis'][i]['address'];last={};known={}
        for e in seq:
            h=e['h'];r=e['r'];data=e['data'];kind=e['event']
            if h not in bases:continue
            frozen,_=paths[h]
            if kind=='base':
                need(data['Rows']==frozen and data['Base']==bases[h] and data['Config']==cfg,'node base')
                known[(h,0)]=replay(bases[h],frozen,dict(Base=bases[h],Path=[]),keys)[2][-1]
            if kind=='advance':
                _,leaders,bodies=replay(bases[h],frozen,data['proof'],keys)
                need(len(leaders)==1+r and leaders[-1]==data['leader'],'wrong later leader')
                known[(h,r)]=bodies[-1]
                if not data['replay']:
                    adv+=1
                    if h==5:round5=max(round5,r)
                    for j,qc in enumerate(data['proof']['Path']):
                        alts.setdefault((h,j),set()).add(tuple(z['Signer'] for z in qc['Votes']))
            if kind=='round':
                body=known[h,r]
                need((body['Proposer'],body['Prefix'])==(data['leader'],data['prefix']),'round cache')
            if kind in ['intent','reconstructed','sealed-tail']:
                need((data['Height'],data['POL'] if kind=='sealed-tail' and data['Kind']=='advance' else data['Round'])==(h,r),'intent context')
                if data['Kind']=='timeout':
                    need(b64(data['Sign']).hex().upper()==H('timeout',known[h,r]),'wrong timeout intent')
                if data['Kind'] in {'proposal','vote'}:
                    slot=(own,h,r,data['Step']);value=(data['Block'],data['Sign'])
                    need(distinct.setdefault(slot,value)==value,'conflicting intent')
                    intent_signatures[slot]=b64(data['Sign'])
            if kind in {'signed','envelope'}:
                vote=kind=='signed';msg=data if vote else data['proposal']
                slot=(own,h,r,msg['type']+1 if vote else 1);block=msg['block_id']
                key=native_id(block) if block['hash'] else ''
                need((msg['height'],msg['round'])==(h,r) and distinct[slot][0]==key,'wrong signed ID')
                signature(native[own],msg['signature'],intent_signatures[slot])
                if vote:
                    need(msg['validator_address']==own and last.setdefault(slot,enc(msg))==enc(msg),'native double vote')
                    native_votes+=1
                else:
                    need(data['signer']==own==known[h,r]['Proposer'],'wrong envelope signer')
                    if msg['pol_round']<0:need(own==data['author'],'fresh author')
                    else:need(0<=msg['pol_round']<r,'bad POL')
            if kind=='decision':need(data['key']==settled[h],'decision mismatch')
            if kind=='applied':need(data==roots[h-1],'applied mismatch')
    # Positive recovery must recover a lock before it reissues any signature.
    cut=x['cut'];recovered=0;resigned=0;rejected=0;absent=0
    if cut:
        sealed=cut['guard'];head=sealed['Head'];a=x['genesis'][index]['address'];pv=cut['pv']
        need(head['Owner']==a and head['Epoch']==epoch and head['Base']==bases[head['Height']],'wrong signer seal')
        signature(keys[a],sealed['Signature'],bytes.fromhex(H('sealed-intents',head)))
        sig=bytes.fromhex(pv['signbytes']);signature(native[a],pv['signature'],sig)
        issued=[z for z in head['Entries'] if z['Step']>0]
        ok=[z for z in issued if z['Height']==int(pv['height']) and z['Round']==pv['round'] and z['Step']==pv['step'] and b64(z['Sign'])==sig]
        need(len(ok)==1,'PV missing from sealed history')
        if case.startswith('after-'):
            opened=[(j,e) for j,e in enumerate(target) if e['event']=='barrier-open' and e['h']>=6]
            need(cut['committed']==(5 if case=='after-commit' else 4) and len(opened)==1,'wrong commit interval')
            j,gate=opened[0]
            if recovery:
                need(case=='after-finalize' and len(recovery)==len(votes)==1 and any(a['action']=='absent-through' and a['h']==7 for a in x['actions']),'missing lag probe')
                need((gate['h'],gate['r'])==(recovery[0]['height'],recovery[0]['round']) and gate['data']['view']['Height']==gate['h'],'wrong live height')
                need(not any(e['event'] in ('intent','envelope','signed','expiry') and e['h']>5 for e in target[:j]),'signed before reentry')
                vote=next(e for e in target[j+1:] if e['event']=='signed')
                need(vote['h']>=gate['h'] and (vote['h'],vote['r'])==(votes[0]['height'],votes[0]['round']),'missing return to voting')
            else:need(gate['h']==6 and not votes,'no direct reentry')
            if case=='after-store':need(data_events(target,'anchored')[0]['data']==settled[5],'no verified anchor')
        elif case=='offline':
            need(any(a['action']=='absent-through' and a['h']==6 for a in x['actions']),'no outage');absent=1
        else:
            need(cut['committed']==4 and head['Height']==5,'wrong crash height')
            pos=next(j for j,z in enumerate(target) if z['event']=='barrier-open' and z['h']==5)
            restored=target[pos]['data'];entry=head['Entries'][-1];v=restored['view']
            unsealed=case.startswith('gap-')
            tail=[z for z in target[:pos] if z['event']=='sealed-tail' and z['h']==5]
            need(len(tail)==int(unsealed),'gap coverage')
            need(restored['covered']==len(head['Entries'])+int(unsealed),'incomplete WAL')
            past=[z['data'] for z in target[:pos] if z['event']=='reconstructed' and z['h']==5]
            need(past[-len(head['Entries']):]==head['Entries'],'reconstruction differs')
            if unsealed:
                entry=tail[0]['data']
                expected={'gap-lock':('vote',3,2),'gap-prevote':('vote',2,1),'gap-expiry':('timeout',0,3),'gap-path':('advance',0,3)}
                need((entry['Kind'],entry['Step'],pv['step'])==expected[case] and entry['Height']==5 and entry['Round']==0,'wrong terminal event')
                need(not any((e['Kind'],e['Round'],e['Step'])==(entry['Kind'],entry['Round'],entry['Step']) for e in head['Entries']),'gap already sealed')
                k=max(j for j,z in enumerate(target[:pos]) if z['event']=='base' and z['h']==5)
                need(not any(z['event'] in ('intent','signed','envelope','expiry') for z in target[k:pos]),'released before barrier')
                if case=='gap-path':
                    p=data_events(target[k:pos],'advance')[0]
                    need(p['r']==1 and p['data']['replay'] and entry['POL']==1 and entry['Block']==v['Prefix'] and v['Round']==1,'wrong gap path')
            for field in ('Height','Round','Lock','Valid','LockRound','ValidRound','Proposer','Prefix'):
                if case=='gap-path' and field=='Round':continue
                need(v[field]==entry[field],'recovered '+field)
            if case in {'post-timeout','gap-expiry'}:
                need(entry['Kind']=='timeout' and entry['Round']==0,'expiry not sealed')
            elif case=='gap-prevote':
                need(data_events(target[pos+1:],'resume-vote')[0]['data']==entry and entry['Block'] and not entry['Lock'],'lost pending prevote')
                rec=[z['data'] for z in data_events(target,'signed') if z['r']==0 and z['data']['type']==1]
                need(len(rec)==1 and native_id(rec[0]['block_id'])==entry['Block'],'wrong resumed prevote')
                proposals=[z['data']['proposal'] for z in data_events(target,'envelope') if z['r']==0]
                need(len(proposals)==1 and proposals[0]['block_id']==rec[0]['block_id'],'missing or altered proposal')
            elif case!='gap-path':
                need(entry['Step']==3 and entry['Lock']==entry['Block']==settled[5] and entry['LockRound']==entry['Round'],'non-locking cut')
                need(data_events(target[pos+1:],'resume-vote')[0]['data']==entry,'different pending precommit')
                rec=[z['data'] for z in data_events(target,'signed') if z['r']==entry['Round'] and z['data']['type']==2]
                before_sign=case in ('lock','gap-lock')
                need(len(rec)==(1 if before_sign else 2) and rec[0]==rec[-1] and native_id(rec[0]['block_id'])==settled[5],'signature changed')
                need(pv['step']==(2 if before_sign else 3),'bad pre/post signing location')
                recovered=1;resigned=int(len(rec)==2)
    if case=='mixed-cohort':
        f=(n-1)//3;ops=x['actions']
        def op(name):
            fields=[v for v in ops if v['action']==name]
            need(len(fields)==1,'operation '+name)
            return fields[0]
        held=op('held');hs=held['holders'];ws=held['delayed'];ss=held['absent'];live=hs+ws
        need(sorted(live+ss)==list(range(n)) and len(hs)==f+1 and len(ws)==len(ss)==f,'cohort sizes')
        need(len([u for u in ops if u['action']=='terminate'])==2*n,'process count')
        stop=op('all-stopped');up=op('reconnected');decided=op('decided-before-return')
        need(up['members']==decided['members']==live and decided['h']==5,'wrong cohort')
        need(held['at_ms']<stop['at_ms']<up['at_ms']<decided['at_ms'] and
            [z['node'] for z in ops if z['action']=='restart' and z['at_ms']>decided['at_ms']]==ss,'premature return')
        active={x['genesis'][i]['address'] for i in live}
        voters={v['validator_address'] for v in x['commits'][4]['signatures'] if v['block_id_flag']==2}
        need(voters==active,'external precommit in deciding cohort')
        prevoters=set()
        for i,cut in zip(live,stop['sealed'],strict=True):
            s=events[i];own=x['genesis'][i]['address'];g=cut['guard'];head=g['Head'];entries=head['Entries'];pv=cut['pv']
            signature(keys[own],g['Signature'],bytes.fromhex(H('sealed-intents',head)))
            signature(native[own],pv['signature'],bytes.fromhex(pv['signbytes']))
            need(head['Owner']==own and head['Epoch']==epoch and head['Base']==bases[5] and cut['committed']==4,'mixed cut')
            need(int(pv['height'])==5 and pv['round']==0 and pv['step']==3 and bytes.fromhex(pv['signbytes'])==b64(entries[-2]['Sign']),'wrong signer')
            last=entries[-1];lock=settled[5] if i in hs else ''
            need(last['Kind']=='timeout' and last['Round']==0 and last['Lock']==lock and entries[-2]['Block']==lock,'wrong initial split')
            j=next(j for j,e in enumerate(s) if e['event']=='barrier-open' and e['h']==5)
            gate=s[j]['data']
            need(gate['covered']==len(entries) and gate['view']['Lock']==lock and gate['view']['Round']==0,'cohort view')
            need([e['data'] for e in data_events(s[:j],'reconstructed')]==entries,'cohort replay')
            a=data_events(s[j+1:],'advance')[0]
            need(a['r']==1 and not a['data']['replay'] and a['data']['lock']==lock,'wrong lock on advance')
            cert=a['data']['proof']['Path'][0]
            need({v['Signer'] for v in cert['Votes']}==active,'outside timeout signer')
            v=[v['data'] for v in data_events(s[:j],'signed') if v['r']==0 and v['data']['type']==1]
            need(len(v)==1 and native_id(v[0]['block_id'])==settled[5],'wrong prevote')
            prevoters.add(own)
        need(prevoters==active and len(prevoters)==q,'no round-zero quorum')
        recovered=len(hs)

    if case=='rolling':
        need(not cut and not any(events) and not any(x['plans']),'unexpected lab traces')
        seq=x['rolling'];need(len(seq)==2*n and length==seq[-1]['voted']+2,'rolling run length')
        need(Counter(s['peer'] for s in seq)==Counter({j:2 for j in range(n)}),'rotation coverage')
        records=[(z['action'],z.get('node'),z.get('h'),z.get('key')) for z in x['actions'] if z['action'] in ('terminate','restart','absent-through','returned')]
        exp=[];start=5
        for s in seq:
            i=s['peer'];who=x['genesis'][i]['address'];a=s['cut'];pv=a['pv'];sealed=a['guard'];head=sealed['Head'];out=s['absent'];back=s['voted']
            exp.extend([('terminate',None,None,'val'+str(i)),('terminate',None,None,'app'+str(i)),('absent-through',i,out,None),('restart',i,None,None),('returned',i,back,None)])
            need(head['Owner']==who and head['Epoch']==epoch and head['Base']==bases[head['Height']],'rotation seal')
            signature(keys[who],sealed['Signature'],bytes.fromhex(H('sealed-intents',head)))
            signature(native[who],pv['signature'],bytes.fromhex(pv['signbytes']))
            if int(pv['height'])==head['Height']:
                slots=[j for j in head['Entries'] if j['Step']==pv['step'] and j['Round']==pv['round'] and j['Height']==head['Height']]
                need(len(slots)==1 and b64(slots[0]['Sign'])==bytes.fromhex(pv['signbytes']),'prior native slot')
            need(s['start']==start and start<=a['committed']+1 and out==max(start,int(pv['height']),head['Height'],a['committed'])+2 and out<back<length,'offline interval')
            def counted(h):
                return any(v['validator_address']==who and v['block_id_flag']==2 and v['signature'] for v in x['commits'][h-1]['signatures'])
            need(not counted(out-1) and not counted(out) and counted(back),'offline signature or missing return')
            start=back+2
        need(records==exp,'rolling operations inconsistent')
    negative=case in {'bad-guard','no-guard','wrong-hrs','bad-wal','no-wal','bad-prefix'}
    quarantines=[z for z in x['actions'] if z['action']=='quarantined']
    need(len(quarantines)==int(negative),'wrong quarantine count')
    if negative:
        f=quarantines[0]
        need(f['status']!=0 and f['signer_unchanged'] and f['reasons'] and f['original_sha256']!=f['fault_sha256'] and any(z['action']=='restore-identical' for z in x['actions']),'weak quarantine')
        rejected=1
    if case=='no-quorum':
        sample=next(z for z in x['actions'] if z['action']=='no-quorum')
        need(sample['published']==q-1 and sample['interval_ms']>=1500,'threshold observation')
    rounds={'gap-path':1,'gap-expiry':1,'one':1,'cycle':n,'two-cycles':2*n,'weighted':n+1,'cert-crash':1,'no-quorum':1,'post-timeout':1,'bad-prefix':1,'offline':1}
    if case not in ('gap-prevote','rolling'):need(creation==rounds.get(case,0),'wrong charge')
    commit=int(x['commits'][4]['round'])
    if case not in ('gap-prevote','rolling'):need(commit=={'reproposal':1,'reproposal-crash':1,'lock-conflict':2}.get(case,1 if case=='mixed-cohort' else creation),'wrong decision round')
    if case in {'reproposal','reproposal-crash','lock-conflict','mixed-cohort'}:
        outer=[e['data'] for s in events for e in data_events(s,'envelope') if e['r']==commit]
        need(len(outer)==1 and outer[0]['author']!=outer[0]['signer'] and outer[0]['proposal']['pol_round']==0 and native_id(outer[0]['proposal']['block_id'])==settled[5],'no unchanged reproposal')
        if case=='lock-conflict':
            other=next(e['data']['proposal']['block_id'] for s in events for e in data_events(s,'envelope') if e['r']==1)
            voted=next(e['data']['block_id'] for e in data_events(target,'signed') if e['r']==1 and e['data']['type']==1)
            need(other!=voted and native_id(voted)==settled[5] and any(e['r']==1 and e['data']['type']==1 and e['data']['block_id']==other for s in events for e in data_events(s,'signed')),'no competing vote')
    if case=='late':
        late=[e for s in events for e in data_events(s,'decision') if e['data']['seenAt']>e['r']==0]
        need(len(late)>=1 and round5>=1,'no late decision')
    return dict(file=path.name,scenario=case,n=n,heights=length,peer_states=n*length,creation=creation,decision=commit,
        max_round=round5,packet_bytes=bytes5,charged_failures=failures,votes=native_votes,
        advances=adv,alternative_subsets=sum(len(v)>1 for v in alts.values()),claims=work,
        interrupted=n if case=='mixed-cohort' else len(x.get('rolling',[]))+int(bool(cut)),lock_resumed=recovered,identical_repeat=resigned,quarantined=rejected)
def aggregate(folder,native=None):
    plan=json.loads((folder/'plan.json').read_bytes())
    logs=[json.loads(l) for l in (folder/'runs.ndjson').read_bytes().splitlines()]
    need([[z['n'],z['case'],z['rep']] for z in logs]==plan['matrix'],'missing or reordered trials')
    need(len(set(map(tuple,plan['matrix'])))==len(logs),'duplicate trial')
    rows=[];epochs=set()
    for z in logs:
        if z['status']!='ok':continue
        f=folder/z['file'];need(f.name==f"{z['n']}_{z['case']}_{z['rep']}.json.gz" and sha(f.read_bytes()).lower()==z['sha256'],'manifest mismatch')
        row=audit(f);need((row['n'],row['scenario'])==(z['n'],z['case']),'wrong label')
        epoch=H('epoch',json.loads(gzip.decompress(f.read_bytes()))['rules'])
        need(epoch not in epochs,'reused epoch');epochs.add(epoch)
        if z['case']=='rolling':
            seq=json.loads(gzip.decompress(f.read_bytes()))['rolling']
            need([[v['peer'],v['delay']] for v in seq]==plan['schedule'][logs.index(z)],'undeclared rotation')
        rows.append(row)
    if native:
        p=subprocess.run([native,folder],capture_output=True,check=True)
        results={e['file']:e for e in map(json.loads,p.stdout.splitlines())}
        need(set(results)=={r['file'] for r in rows},'native audit dimensions')
        for r in rows:
            t=results[r['file']];need(r['votes']==t['votes'] and t['commits']==r['heights'],'native mismatch')
    sums={k:sum(r[k] for r in rows) for k in ['heights','peer_states','charged_failures','votes','advances','claims','alternative_subsets','interrupted','lock_resumed','identical_repeat','quarantined']}
    return rows,dict(planned=len(logs),completed=len(rows),by_n=dict(Counter(str(r['n']) for r in rows)),scenarios=sorted(set(r['scenario'] for r in rows)),**sums)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder',type=Path);p.add_argument('--native',type=Path)
    p.add_argument('--write',action='store_true');p.add_argument('--single',action='store_true')
    a=p.parse_args()
    if a.single:print(json.dumps(audit(a.folder)));sys.exit(0)
    rows,s=aggregate(a.folder,a.native)
    if a.write:
        (a.folder/'summary.json').write_bytes(enc(s)+b'\n')
        with (a.folder/'trials.csv').open('w',encoding='utf8',newline='') as f:
            w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)
    else:
        need(json.loads((a.folder/'summary.json').read_bytes())==s,'summary mismatch')
        with (a.folder/'trials.csv').open(encoding='utf8',newline='') as f:
            need(list(csv.DictReader(f))==[{k:str(v) for k,v in row.items()} for row in rows],'CSV mismatch')
    print(json.dumps(s))
