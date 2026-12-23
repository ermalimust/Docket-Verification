"""Diagnostic only. Count refusals by observed relative height in separate runs.
Use python code/delivery.py NEW_OUTPUT [--pilot].
"""
import argparse, zipfile, shutil, os, json, random, collections
from pathlib import Path
import matrix as m
from quorums import diagnose,counters
def run(args):
    m.check(m.sha(args.archive.read_bytes())=='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f','archive pin')
    with zipfile.ZipFile(args.archive) as z:
        def read(name):return z.read('experiments/'+name).decode('utf-8-sig').replace('\r','')
        spec=json.loads(read('configs/experiments/SUSTAINED_SPEC.json'))
        runner=counters(m.instrument(read('runners/run_sustained_campaign.mjs'),True))
        data={'code/bft_prototype/old.mjs':m.observe(diagnose(read('code/bft_prototype/replica.mjs'))).encode(),
              'code/bft_prototype/new.mjs':m.observe(diagnose((m.SRC/'experiments/code/bft_prototype/replica.mjs').read_text(encoding='utf8'))).encode(),
              'runners/control_auth.mjs':read('runners/control_auth.mjs').encode()}
    m.node=shutil.which('node.exe') or shutil.which('node')
    m.env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
    out=args.out;out.mkdir(parents=True,exist_ok=False)
    spec['campaigns']['tail'].update(n=[4] if args.pilot else [4,7,16],heights=8 if args.pilot else 100,warmup_heights=2 if args.pilot else 10,replicates=1)
    jobs=list(m.campaign(spec,'tail',True))
    for k,j in enumerate(jobs):
        if (k+k//2)%2:j['arms']='new,old'
    random.Random(1221).shuffle(jobs)
    (out/'plan.json').write_text(json.dumps(dict(spec=spec['campaigns']['tail'],jobs=jobs),indent=2))
    stats={k:collections.Counter() for k in ('old','new')}
    for j in jobs:
        r=m.do_pair(j,out,data,runner,spec,True)
        m.check(r['match'],'diagnostic pair')
        for e in r['rows']:
            a=e['audit'];stats[a['arm']].update(a['counts'])
        m.emit(dict(id=j['id'],match=r['match']))
    m.emit(dict(counts=stats))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('--archive',type=Path,default=Path('xuzhe-TDSC_260810_[expri]/release/reproducibility/Docket_Reproducibility_Package.zip'))
    p.add_argument('--pilot',action='store_true')
    run(p.parse_args())
