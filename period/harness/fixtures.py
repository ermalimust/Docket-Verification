"""Signed, deterministic-content fixtures. The issuer exists only in process memory."""
import base64,hashlib,json
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
def enc(x):return json.dumps(x,separators=(',',':')).encode()
def b64(b):return base64.b64encode(b).decode()
def sha(b):return hashlib.sha256(b).digest()
def disp(b):return sha(b).hex().upper()
def task(i):
 raw=('Artifact for the local application benchmark %012d\n'%i+'X'*54).encode()
 assert 64<len(raw)<=128
 return dict(task_id='job-%09d'%i,artifact_sha256=disp(raw),chunk_size=64,chunk_count=2,
             merkle_root=disp(b'\x01'+sha(b'\x00'+raw[:64])+sha(b'\x00'+raw[64:])),verifier_version='sha256-chunk-merkle-v1')
def generate(home,subjects,size):
 key=Ed25519PrivateKey.generate()
 p=home/'p';p.mkdir()
 policy=dict(schema='accuchain-artifact-policy-config-1',policy_id='software-artifact-integrity-v1',
   replay_domain='release-artifact-verification',verifier_version='sha256-chunk-merkle-v1',
   public_key_base64=b64(key.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)))
 (p/'policy-public.json').write_bytes(enc(policy))
 with (p/'input.ndjson').open('xb') as f:
  for i in range(size):
   item=task(i)
   digest=disp(b'accuchain-artifact-commitment-v1\0'+enc(dict(domain=policy["replay_domain"],policy_id=policy['policy_id'],task=item)))
   claim=dict(schema='accuchain-artifact-work-claim-1',subject=subjects[i%len(subjects)],policy_id=policy['policy_id'],
          replay_domain=policy['replay_domain'],task=item,amount=2,source_height=1,expiry_height=1000000,nonce='run-%09d'%i,commitment=digest)
   claim['signature']=b64(key.sign(enc(claim)))
   f.write(enc(claim)+b'\n')

