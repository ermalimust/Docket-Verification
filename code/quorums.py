"""Repeat the 114 timeout-enabled short cases, observing quorum composition.
For each attempt, retain only signer names and digests, without credentials.
Usage: python code/quorums.py OUTPUT [--pilot] [--archive ORIGINAL_ZIP]
"""
import argparse, json, hashlib, random, zipfile, shutil
from pathlib import Path
import matrix as m
from collections import Counter
def diagnose(text):
    """Only enrich existing local diagnostics. Predicate, replies and decisions are unchanged."""
    for kind in ['prepare','commit']:
        needle='throw new Error("'+kind+' context mismatch");'
        text=m.once(text,needle,'throw new Error("'+kind+' context "+(Number(message.body.height)<Number(currentHeight())?"past":Number(message.body.height)>Number(currentHeight())?"future":"current root"));')
    return m.once(text,'throw new Error("timeout vote body not locally valid");',
        'throw new Error("timeout context "+(Number(vote.body.height)<Number(currentHeight())?"past":Number(vote.body.height)>Number(currentHeight())?"future":Number(vote.body.round)<Number(expected.round)?"past round":"other"));')
def counters(runner):
    runner=m.once(runner,'const order=[], offsets=[]','const counts={};const order=[], offsets=[]')
    runner=m.once(runner,'for(const ev of events){','''for(const ev of events){
      if(["REQUEST_REJECTED","SEND_REJECTED","SEND_FAILED","AUTO_DRIVE_ERROR","PERSIST_FAILED","METRICS_WRITE_FAILED"].includes(ev.type)){
        const reason=ev.type+" "+(ev.error || ev.status || ev.message || ev.code || "unspecified");
        counts[reason]=(counts[reason] || 0)+1;
      }''')
    return m.once(runner,'const audit={','const audit={counts,')
def event(text):
    return m.once(m.observe(diagnose(text)),'audit_items: proposal.body.work_admissions.length,','''audit_items: proposal.body.work_admissions.length,
    audit_proofs: proposal.body.timeout_qcs.map(x=>({id:x.qc_digest,signers:x.proof.map(p=>p.signer_id)})),
    audit_semantics: crypto.createHash("sha256").update(canonicalize({...proposal.body,
      timeout_qcs: proposal.body.timeout_qcs.map(({body,qc_digest})=>({body,qc_digest}))})).digest("hex"),''')
def sources(arc):
    m.check(m.sha(arc.read_bytes())=='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f','archive')
    with zipfile.ZipFile(arc) as z:
        def read(name):return z.read('experiments/'+name).decode('utf-8-sig').replace('\r','')
        data={'code/bft_prototype/old.mjs':event(read('code/bft_prototype/replica.mjs')).encode(),
              'code/bft_prototype/new.mjs':event((m.SRC/'experiments/code/bft_prototype/replica.mjs').read_text(encoding='utf8')).encode(),
              'runners/control_auth.mjs':read('runners/control_auth.mjs').encode()}
        spec=json.loads(read('configs/experiments/MEASUREMENT_SPEC.json'))
        runner=m.instrument(read('runners/run_measurement_campaign.mjs'),False)
        runner=m.once(runner,"let received=0","let certView=null; let received=0")
        runner=m.once(runner,'const index=count++;','''const index=count++;
      if(Number(ev.height)===2) {
        const v={proof:ev.audit_proofs,core:ev.audit_semantics,author:ev.proposer,digest:ev.proposal_digest,root:ev.state_root};
        demand(v.proof.length===1,"unexpected timeout count");
        if(!certView)certView=v;
        demand(JSON.stringify(v)===JSON.stringify(certView),"nodes disagree on proposal");
      }''')
        runner=m.once(runner,'const audit={arm,start,end','const audit={certView,arm,start,end')
        runner=counters(runner)
        return spec,data,runner
def run(args):
    m.node=shutil.which('node.exe') or shutil.which('node')
    m.env={k:v for k,v in m.os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
    spec,data,runner=sources(args.archive)
    out=args.out
    jobs=[j for camp in ['pilot','main','ablation'] for j in m.campaign(spec,camp,False)
          if 'TOP_SILENT' in j['id'] and 'B3_NO_TIMEOUT' not in j['id']]
    m.check(len(jobs)==114,'prespecified cases')
    if args.pilot:jobs=[jobs[0],jobs[4]]
    random.Random(201226).shuffle(jobs)
    out.mkdir(parents=True,exist_ok=False)
    (out/'plan.json').write_text(json.dumps(jobs,indent=2))
    hist=Counter()
    for k,j in enumerate(jobs,1):
        row=m.do_pair(j,out,data,runner,spec,False)
        a,b=[e['audit']['certView'] for e in row['rows']]
        for key in ['core','author','root']:m.check(a[key]==b[key],'unexpected '+key)
        pa,pb=a['proof'][0],b['proof'][0]
        m.check(pa['id']==pb['id'],'body digest mismatch')
        same=pa['signers']==pb['signers']
        for p in [pa,pb]:m.check(len(set(p['signers']))==row['rows'][0]['q'],'unexpected signatures')
        m.check(same==(a['digest']==b['digest'])==row['match'],'unexpected proposal difference')
        hist['same_signers_and_proposal' if same else 'different_signers_and_proposal']+=1
        if k%10==0 or k==len(jobs):m.emit(dict(pairs=k,**hist))
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    parser.add_argument('--archive',type=Path,default=Path('xuzhe-TDSC_260810_[expri]/release/reproducibility/Docket_Reproducibility_Package.zip'))
    parser.add_argument('--pilot',action='store_true')
    run(parser.parse_args())
