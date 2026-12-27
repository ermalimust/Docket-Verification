"""Replay compact benchmark inputs, native digests and every application state.
With --native, also reconstruct protobuf blocks and verify native commits.
Run evaluate.py on the same records to check order and clock metrics.
"""
import argparse,gzip,json,hashlib,base64,subprocess,sys,struct
from pathlib import Path
from collections import Counter
here=Path(__file__).resolve().parent
sys.path.insert(0,str(here.parent/'recovery3'))
from audit import need,H,enc,b64,sha,signature,projection,choose,replay,native_id
from evaluate import emit

def read(f):return json.loads(gzip.decompress(f.read_bytes()))
def claimed(raw,pub):
    x=json.loads(raw);need(len(raw)==727 and raw==enc(x),'unexpected input size or encoding')
    sig=x.pop('signature');body=enc(x);t=x['task']
    signature(b64(pub['public_key_base64']),sig,body)
    need(x['policy_id']==pub['policy_id']and x['replay_domain']==pub['replay_domain']and
        t['verifier_version']==pub['verifier_version']and x['schema']=='accuchain-artifact-work-claim-1','policy')
    a=sha(b'accuchain-artifact-commitment-v1\0'+enc(dict(domain=x['replay_domain'],policy_id=x['policy_id'],task=t)))
    need(x['commitment']==a and x['amount']==t['chunk_count']==2 and t['chunk_size']==64,'claim commitment')
    u=sha(b'accuchain-exact-work-id-v1\0'+body)
    v=sha(('\0'.join(['accuchain-semantic-nullifier-v1',x['policy_id'],x['replay_domain'],a])).encode())
    return u,v,x
def audit_run(arm,row,fixture,inputs,claims):
    public=fixture['policy'];gen=json.loads(b64(fixture['genesis']));ch=gen['chain_id']
    native=sorted(z['address']for z in gen['validators'])
    previous=b64(row['PreApp'])
    if arm!='P':
        s=json.loads(b64(row['Initial']))
        need(sha(enc(s))==previous.hex().upper()and s['height']==row['First'],'warm checkpoint')
        need(not s['accepted_ids']and not s['nullifiers']and s['baseline']==1 and s['cap']==64 and
             s['policy_key']==b64(public['public_key_base64']).hex().upper()and s['policy_id']==public['policy_id']and
             s['replay_domain']==public['replay_domain']and s['verifier_version']==public['verifier_version'],'wrong policy')
        vals=s['validators'];need([v['address']for v in vals]==native and all(v['work']==0 and v['weight']==1 for v in vals),'initial projection')
        work={v['address']:v for v in vals}
        if arm=='T':
            rules=fixture['rules'];epoch=H('epoch',rules)
            keys={m['Address']:b64(m['Key']) for m in rules['Members']}
            need(list(keys)==native and len(set(keys.values()))==4 and all(m['Power']==1 for m in rules['Members']) and
                 epoch==s['timeout_epoch']and rules['Chain']==ch,'timeout epoch')
    normal=0;controlled=0;prev=row['Predecessor'];weights=[]
    for z in row['Blocks']:
        height=z['Height'];users=z['Users']
        need(z['Wire']['header']['app_hash']==previous.hex().upper()and z['Wire']['header']['last_block_id']==prev,'execution order')
        if arm=='P':
            dig=hashlib.sha256();dig.update(previous);dig.update(struct.pack('>Q',height))
            for i in users:
                tx=inputs[i];dig.update(struct.pack('>Q',len(tx)));dig.update(tx)
            previous=dig.digest()
        else:
            if arm=='T':
                packet=json.loads(b64(z['Path']));frozen=projection(s)
                base=dict(Version='docket-timeout-v1',Chain=ch,Epoch=epoch,Height=height,
                    Previous=native_id(prev,'previous'),PreState=sha(enc(s)),Schedule=H('rows',frozen))
                rows,leaders,_=replay(base,frozen,packet,keys)
                need(leaders[-1]==z['Author']and enc(packet)==b64(z['Path'])and len(packet['Path'])<=z['Round'],'T author')
                controlled+=len(packet['Path'])
                for v,a in zip(vals,rows,strict=True):v['priority']=a['Priority']
            s['height']=height
            for i in users:
                u,v,x=claims[i]
                need(x['source_height']<=height<=x['expiry_height'],'claim timing')
                m=work[x['subject']];m['work']+=x['amount'];m['weight']=1+min(m['work'],64)
                s['accepted_ids'].append(u);s['nullifiers'].append(v)
            s['accepted_ids'].sort();s['nullifiers'].sort()
            rows=projection(s);s['proposer']=choose(rows,set())
            if arm!='T':
                for v,a in zip(vals,rows,strict=True):v['priority']=a['Priority']
            raw=enc(s);previous=hashlib.sha256(raw).digest()
            need(z['Next']==s['proposer']and z['Event']==4*((len(raw)+2)//3) and sum(t['priority']for t in vals)==0,'application projection')
            need(b64(z['Marker'])==enc(dict(schema='accuchain-cometbft-proposal-commitment-1',height=height,app_hash=sha(raw))),'marker')
        need(b64(z['App'])==previous,'state hash')
        prev=dict(hash=z['Hash'],parts=z['Parts']);normal+=len(users)
    return normal,controlled
def main(folder,native=None,write=False):
    logs=list(map(json.loads,(folder/'runs.ndjson').read_bytes().splitlines()))
    records={}
    for rep in sorted({e['rep']for e in logs}):
        fixture=read(folder/f'input-{rep}.json.gz')
        data=[b64(t)for t in fixture['inputs']]
        claims=[claimed(t,fixture['policy'])for t in data]
        need(len({u for u,v,w in claims})==len({v for u,v,w in claims})==len(claims),'duplicate fixture')
        subjects=[z['address']for z in json.loads(b64(fixture['genesis']))['validators']]
        order=[0,0,0,1,2,3]
        need(all(z['subject']==subjects[order[j%6]] for j,(u,v,z)in enumerate(claims)),'subject sequence')
        for e in logs:
            if e['rep']!=rep or e['status']!='ok':continue
            f=e['file'];row=read(folder/f)
            users,qcs=audit_run(e['arm'],row,fixture,data,claims)
            need(users==e['stats']['observed'],'replayed amount')
            records[f]=[len(row['Blocks']),users,qcs]
    r=dict(runs=len(records),blocks=sum(x[0]for x in records.values()),transactions=sum(x[1]for x in records.values()),
       timeout_entries=sum(x[2]for x in records.values()))
    emit(folder,'replay.json',(json.dumps(dict(**r,files=records),indent=1)+'\n').encode(),write)
    if native:
        s=json.loads(subprocess.check_output([native,folder]))
        need(s['runs']==r['runs']and s['blocks']==r['blocks']and s['commit_signatures']>=3*s['blocks'],'native totals')
        emit(folder,'native.json',(json.dumps(s,indent=1)+'\n').encode(),write)
        print(s)
    print(r)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path);p.add_argument('--native',type=Path);p.add_argument('--write',action='store_true')
    a=p.parse_args();main(a.folder,a.native,a.write)
