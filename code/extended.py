"""Longer observation window for the two loads with short delays in the initial test.
Run from the project root with the separately pinned original release.
Uses the exact same sampler, warm-up, rate schedule and treatment as clients.py.
Windows on the same run are paired observations, not independent replications.
"""
from pathlib import Path
import argparse,json,shutil,tempfile
import clients as c
m=c.m
def run(a):
    raw=c.prepare(a.archive);out=a.out
    # Four repetitions balanced by both load and treatment order.
    # The "new,old" order occurs twice at each rate.
    jobs=[]
    for i,rates in enumerate([(100,200),(200,100),(200,100),(100,200)],1):
        for r in rates:
            jobs.append(dict(id=f'long{r}_r{i}',rate=r,rep=i,
              arms=('old,new' if (i+(r==200))%2 else 'new,old')))
    plan=dict(seconds=32,allowance=45,replicas=7,batch=16,arms=['old','new'],jobs=jobs,
        source={name:m.sha(v.encode('utf8')) for name,v in raw.items()},
        driver=m.sha(Path(__file__).read_bytes()),sampler=m.sha(Path(c.__file__).read_bytes()),
        scripts={x:m.sha((c.src/x).read_bytes()) for x in ['clients.mjs','matrix.mjs','matrix.py',
            'experiments/code/bft_prototype/checkpoint.mjs','experiments/code/bft_prototype/replica.mjs']})
    short=json.loads((a.reference/'plan.json').read_bytes())
    m.check(short['source']==plan['source'] and short['driver']==plan['sampler'],'short reference changed')
    if a.resume:m.check(json.loads((out/'plan.json').read_bytes())==plan,'design drift')
    else:
        out.mkdir(parents=True,exist_ok=False)
        (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf8')
    saved=out/'pairs.ndjson'
    done=[json.loads(x)['job'] for x in saved.read_text().splitlines()] if saved.exists() else []
    m.check(done==jobs[:len(done)],'completion prefix')
    for j in jobs[len(done):]:
        m.check(shutil.disk_usage(tempfile.gettempdir()).free>4*1024**3,'insufficient free scratch space')
        c.do_pair(j,raw,out,plan['seconds'],plan['allowance'])
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('--archive',type=Path,default=Path('xuzhe-TDSC_260810_[expri]/release/reproducibility/Docket_Reproducibility_Package.zip'))
    p.add_argument('--reference',type=Path,default=c.src.parent/'evidence/clients')
    p.add_argument('--resume',action='store_true')
    run(p.parse_args())
