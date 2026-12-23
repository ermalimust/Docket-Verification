"""Audit and intervene on the single long-pair schedule difference.
Usage: python code/replay16.py OUTPUT [--pilot] [--audit-only]
Reuse the original campaign setup in isolated scratch directories. The initial
test checks the measured order, independently of a fresh run. We do not retain
trial signing keys. Fresh model replay therefore verifies a mechanism rather
than claiming to reconstruct the original state root byte for byte.
"""
from pathlib import Path
import csv,io,gzip,subprocess,os,shutil,tempfile,zipfile,json,argparse,socket
from contextlib import ExitStack
from collections import Counter
import matrix as m
def audit(path):
    pair='deeptail-n16-B0_NATIVE-LAN-b0-r01'
    arms={}
    with gzip.open(path/'traces.csv.gz','rt',encoding='utf8') as raw:
        for line in raw:
            if not line.startswith('# '+pair+' '):continue
            key=line.strip().split()[-1]
            data=[next(raw) for _ in range(5051)]
            arms[key]=list(csv.DictReader(data))
    x,y=arms['old'],arms['new']
    z=[r['proposer'] for r in y[:16]]
    m.check(len(set(z))==16,'not one cycle')
    for h,(a,b) in enumerate(zip(x,y),1):
        m.check(int(a['height'])==int(b['height'])==h,'height')
        m.check(int(a['round'])==(h==16) and b['round']=='0' and a['items']==b['items']=='0','inputs')
        m.check((a['state_root']==b['state_root'])==(h<16),'root equality')
        m.check(b['proposer']==z[(h-1)%16] and a['proposer']==z[(h-1+(h>=16))%16],'author replay')
    pairs=[json.loads(line) for line in (path/'pairs.ndjson').read_text().splitlines()]
    a,b=next(r['rows'] for r in pairs if r['job']['id']==pair)
    m.check(a['audit']['arm']=='old' and b['audit']['arm']=='new','order')
    m.check(a['authorization_hash']==b['authorization_hash'],'authorization')
    return dict(source=pair,cycle=z,model_matched=[len(x),len(y)],first_change=16,
        intercommit_v1_ms=[int(t[15]['v1_ms'])-int(t[14]['v1_ms']) for t in (x,y)],
        latency_h16=[float(t[15]['latency_ms']) for t in (x,y)],different_roots=5035,
        counts={k:dict(Counter(u['proposer'] for u in arm)) for k,arm in arms.items()})
def prepare(arc,pilot):
    m.check(m.sha(arc.read_bytes())=='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f','archive')
    with zipfile.ZipFile(arc) as z:
        def read(n):return z.read('experiments/'+n).decode('utf-8-sig').replace('\r','')
        spec=json.loads(read('configs/experiments/SUSTAINED_SPEC.json'))
        spec['campaigns']['deeptail'].update(n=[16],warmup_heights=0,heights=24 if pilot else 64,replicates=1)
        job=next(m.campaign(spec,'deeptail',True))
        data={'code/bft_prototype/old.mjs':m.observe(read('code/bft_prototype/replica.mjs')),
            'code/bft_prototype/new.mjs':m.observe((m.SRC/'experiments/code/bft_prototype/replica.mjs').read_text(encoding='utf8')),
            'runners/control_auth.mjs':read('runners/control_auth.mjs'),
            'configs/experiments/SUSTAINED_SPEC.json':json.dumps(spec)}
        s=m.instrument(read('runners/run_sustained_campaign.mjs'),True).split('const ordinal=Number(process.env.ORDINAL)')[0]
        s=m.once(s,'silent_heights: [],','silent_heights: branch==="1" && validator.identity_id===expected16(genesis) ? ["16"] : [],')
        s=m.once(s,'path.join(runsDir, arm, caseSpec.case_id)','path.join(runsDir, branch, arm, caseSpec.case_id)')
        s=m.once(s,'path.join(runsDir, arm, id)','path.join(runsDir, branch, arm, id)')
        s=m.once(s,"'trace_'+arm+'.csv',csv,{flag:'wx'}","'trace_'+arm+'.csv',csv,{flag:'w'}")
        data['runners/replay16.mjs']=s+(m.SRC/'replay16.mjs').read_text(encoding='utf8')
    return data,job
def run(args):
    original=audit(args.evidence)
    m.emit(original)
    if args.audit_only:return
    data,job=prepare(args.archive,args.pilot)
    node=shutil.which('node.exe') or shutil.which('node')
    env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
    orders=['old0,new0,new1,old1','new1,old1,old0,new0','old1,new0,old0,new1']
    results=[]
    for order in orders[:1 if args.pilot else 3]:
        with tempfile.TemporaryDirectory(prefix='shift_') as tmp:
            m.check('onedrive' not in tmp.lower(),'temporary directory must be local')
            wd=Path(tmp)
            with ExitStack() as stack:
                for i in range(16):
                    s=stack.enter_context(socket.socket())
                    s.bind(('127.0.0.1',19400+i))
            shutil.copytree(m.SRC/'experiments/code',wd/'experiments/code')
            for n,s in data.items():
                p=wd/'experiments'/n;p.parent.mkdir(exist_ok=True,parents=True)
                p.write_text(s,encoding='utf8')
            result=subprocess.run([node,'experiments/runners/replay16.mjs','--campaign','deeptail'],cwd=wd,
                env=env|dict(ORDER=order,ORDINAL=str(job['ordinal']),CASE_ID=job['id']),capture_output=True,timeout=270)
            m.check(result.returncode==0,result.stderr[-1450:].decode('utf8','replace'))
            row=json.loads((wd/'checked.json').read_bytes())
            results.append(row)
            m.emit(dict(order=order,model=row['model'],heights=len(row['records'][0]['blocks'])))
    args.out.mkdir(parents=True,exist_ok=False)
    (args.out/'intervention.json').write_text(json.dumps(dict(trace=original,repetitions=results),indent=1)+'\n',encoding='utf8')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path,nargs='?',default=m.SRC.parent/'evidence/shift')
    p.add_argument('--archive',type=Path,default=Path('xuzhe-TDSC_260810_[expri]/release/reproducibility/Docket_Reproducibility_Package.zip'))
    p.add_argument('--evidence',type=Path,default=m.SRC.parent/'evidence/matrix')
    p.add_argument('--pilot',action='store_true')
    p.add_argument('--audit-only',action='store_true')
    run(p.parse_args())
