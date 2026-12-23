"""Offline reconstruction of ONE fully identified missing local decision, RC7 only.

All inputs must be offline copies. A trusted PUBLIC genesis-state file is
required. Never use a config containing private keys. Output must be new.
No in-place changes. No migration of older snapshots or truncated journals.
The caller must still reconcile host locks and check against the live chain.
"""
from pathlib import Path
import argparse, hashlib, json, os, subprocess, shutil, tempfile
def check(ok,message):
    if not ok: raise ValueError(message)
def sha(b): return hashlib.sha256(b).hexdigest()
def lines(b):
    check(b and b.endswith(b'\n'),'incomplete local records')
    return [json.loads(x) for x in b.splitlines()]
def write(p,b):
    with p.open('xb') as f:
        f.write(b); f.flush(); os.fsync(f.fileno())
def repair(genfile,local,donor,out,identity):
    local=Path(local).resolve(strict=True)
    genfile=Path(genfile).resolve(strict=True)
    donor=Path(donor).resolve(strict=True)
    out=Path(out)
    parent=out.parent.resolve(strict=True)
    check(out.name not in ('','.','..'),'invalid output')
    out=parent/out.name
    check(not out.exists() and not out.is_symlink() and not out.is_relative_to(local)
          and not out.is_relative_to(donor.parent),'use a new output outside both input directories')
    check(not (local/'state.json.tmp').exists(),'unexpected staged image, reconcile separately')
    genesis=json.loads(genfile.read_bytes())
    check(set(genesis)=={'height','gamma','lambda','omega','state_root'},'requires a public genesis state')
    g=genesis['gamma'];n=len(g['validators']);q=int(g['q']);f=int(g['f'])
    members={e['identity_id'] for e in g['validators']}
    check(identity in members and len(members)==n and 0<=f<q<=n-f and 2*q>n+f,'quorum or identity')
    jb=(local/'decisions.ndjson').read_bytes()
    eb=(local/'events.ndjson').read_bytes()
    sb=(local/'state.json').read_bytes()
    witness=donor.read_bytes()
    j=lines(jb);e=lines(eb);header=j[0];image=json.loads(sb)
    check(header['node']==identity and header['genesis']==genesis['state_root'] and
          header['format']=='docket-decisions-v1','origin mismatch')
    h=int(header['height'])+len(j)
    check(image['height']==str(h-1),'repair accepts exactly one newer decision')
    ahead=[x for x in e if x.get('type')=='DECIDED' and x.get('height')==str(h)]
    check(len(ahead)==1 and ahead[0]['identity_id']==identity,'missing unique local decision')
    event=ahead[0]
    check(not any(x.get('type')=='COMMITTED' and int(x['height'])>=h for x in e),'commit event already present')
    check(witness.endswith(b'\n'),'incomplete witness file')
    wh=json.loads(witness.split(b'\n',1)[0])
    check(wh['node']!=identity and wh['node'] in members and {**wh,'node':identity}==header,'invalid peer configuration')
    records=witness.splitlines()
    check(len(records)>len(j),'no matching peer height')
    row=json.loads(records[len(j)])
    p=row['proposal']
    check(p['body']['height']==str(h) and p['body']['predecessor_state_root']==image['state_root']
        and row['state_root']==event['state_root'] and p['digest']==event['proposal_digest'],'decision evidence differs')
    # Only the signed decision for the one missing height is taken from the peer.
    # A matching digest is insufficient. The JS verifier replays the full local
    # chain and verifies every signed quorum before publication.
    reconstructed=jb+records[len(j)]+b'\n'
    with tempfile.TemporaryDirectory(prefix='build_docket_',dir=parent) as tmp:
        basedir=Path(tmp).resolve(strict=True)
        check(basedir.parent==parent and basedir.name.startswith('build_docket_'),'staging root')
        cand=basedir/'checked'
        cand.mkdir()
        for name,content in [('decisions.ndjson',reconstructed),('events.ndjson',eb),('state.json',sb)]:
            write(cand/name,content)
        env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
        res=subprocess.run([shutil.which('node.exe') or shutil.which('node'),str(Path(__file__).resolve().with_name('repair.mjs')),
            str(cand),identity,str(genfile),str(h),event['state_root']],capture_output=True,env=env,timeout=240)
        check(res.returncode==0,'candidate failed signed replay or the second recovery check')
        summary=json.loads(res.stdout)
        summary.update(kind='offline application-state candidate only',identity=identity,donor=wh['node'],
          original_log_sha256=sha(jb),reconstructed_log_sha256=sha(reconstructed),
          decision_digest=p['digest'],source_height=h-1,host_lock_recovery=False)
        write(cand/'RECONSTRUCTION.json',(json.dumps(summary,indent=2)+'\n').encode())
        check(cand.resolve().parent==basedir and not out.exists() and not out.is_symlink(),'output changed')
        # Single-writer parent is required. The destination did not previously exist.
        os.rename(cand,out)
    return summary
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    for flag in ['genesis','local','peer-journal','out']:parser.add_argument('--'+flag,type=Path,required=True)
    parser.add_argument('--identity',required=True)
    a=parser.parse_args()
    print(json.dumps(repair(a.genesis,a.local,a.peer_journal,a.out,a.identity)))
