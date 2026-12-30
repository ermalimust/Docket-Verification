from verify import read, json, U, enc, check, sha, key, hashlib
def fixture(p):
 a=read(p);g=json.loads(U(a['Genesis']));v=g['validators'];m=[q['address']for q in v]
 check(len(set(m))==len(m) in [4,7,16] and all(int(q['power'])==1 for q in v),'fixed membership')
 for q in v:check(sha(U(q['pub_key']['value']))[:40]==q['address'],'genesis identity')
 from design import layout
 focus,rank,_=layout(a['rep'])
 check(len(m)==4 and m[focus]==sorted(m)[rank] and m==[sorted(m)[(rank+i-focus)%4] for i in range(4)],'rotation')
 sub=a['subjects'];check(sub==[m[focus]]*3+[v for i,v in enumerate(m) if i!=focus] and len(a['Inputs'])==54,'work assignment')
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
