"""Client-observed rates and response times in a new 7-node signed test.
Independent clocks are never subtracted. Only connects to throw-away local
replicas. No private key from any existing cluster is read or retained.
Run python code/clients.py OUTPUT [--pilot] [--resume].
"""
from pathlib import Path
import argparse, json, hashlib, random, os, zipfile, socket, shutil, csv, subprocess, tempfile, time
import matrix as m
src=m.SRC
def instrument(text):
    s=m.once(text,'const committedDigests = new Set();','const committedDigests = new Set();\nconst auditWork=[];')
    s=m.once(s,'event("COMMITTED", {','''for(const w of proposal.body.work_admissions)auditWork.push([w.work_id,state.height]);
  event("COMMITTED", {
    observed_items:proposal.body.work_admissions.length,''')
    return m.once(s,'accepted_ids_count: state.lambda.accepted_ids.length,','''accepted_ids_count: state.lambda.accepted_ids.length,
          changes:auditWork.slice(Number(query.get("since")||0)),''')
def prepare(path):
    m.check(m.sha(path.read_bytes())=='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f','wrong release')
    with zipfile.ZipFile(path) as z:
        def read(name):return z.read('experiments/'+name).decode('utf-8-sig').replace('\r','')
        s=m.instrument(read('runners/run_sustained_campaign.mjs'),True)
        s=s.split('  // Deterministic preload:')[0]
        m.check(s.endswith('\n') and s.count('async function stopAll()')==1 and 'async function preload()' not in s,'template drift')
        s=m.once(s,'const totalHeights = campaign.warmup_heights + campaign.heights;','const totalHeights = 100000;')
        s+=(src/'clients.mjs').read_text(encoding='utf8')
        raw={'code/bft_prototype/old.mjs':instrument(read('code/bft_prototype/replica.mjs')),
             'code/bft_prototype/new.mjs':instrument((src/'experiments/code/bft_prototype/replica.mjs').read_text(encoding='utf8')),
             'runners/control_auth.mjs':read('runners/control_auth.mjs'),
             'configs/experiments/SUSTAINED_SPEC.json':read('configs/experiments/SUSTAINED_SPEC.json'),
             'runners/client.mjs':s}
    return raw
def write_csv(p,rows):
    with p.open('w',encoding='utf8',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
def do_pair(job,raw,out,secs,allowance):
    # Preflight only our own intended loopback ports.
    for port in range(19400,19407):
        with socket.socket() as v:v.bind(('127.0.0.1',port))
    with tempfile.TemporaryDirectory(prefix='clients_') as tmp:
        m.check('onedrive' not in tmp.lower(),'temporary folder')
        root=Path(tmp);ex=root/'experiments'
        shutil.copytree(src/'experiments/code',ex/'code')
        for path,s in raw.items():
            p=ex/path;p.parent.mkdir(parents=True,exist_ok=True)
            p.write_text(s,encoding='utf8',newline='\n')
        env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
        env.update(RATE=str(job['rate']),REP=str(job['rep']),ARMS=job['arms'],DURATION=str(secs),ALLOWANCE=str(allowance))
        a=subprocess.run([shutil.which('node.exe') or shutil.which('node'),'experiments/runners/client.mjs','--campaign','tail'],
            cwd=root,capture_output=True,encoding='utf8',errors='replace',env=env)
        if a.returncode:
            m.append(out/'exception.ndjson',dict(job=job,code=a.returncode,application_error=a.stderr.splitlines()[3:5]))
            raise RuntimeError(a.stderr[-1100:])
        results=[]
        for arm in job['arms'].split(','):
            item=json.loads((root/(arm+'.json')).read_bytes());sm=item['summary']
            results.append(sm)
            for k in ['shots','prefix']:
                p=out/(job['id']+'_'+arm+'_'+k+'.csv')
                write_csv(p,item[k])
                sm[k+'_checksum']=m.sha(p.read_bytes())
        m.check(results[0]['input_hash']==results[1]['input_hash'] and results[0]['auth']==results[1]['auth'],'pair inputs')
        m.append(out/'pairs.ndjson',dict(job=job,rows=results))
        m.emit(dict(job=job['id'],rows=[[r[k] for k in ('arm','by_deadline','final','p99','lag_p99')] for r in results]))
def run(a):
    raw=prepare(a.archive);out=a.out
    rates=[10,400] if a.pilot else [10,25,50,100,200,400]
    secs,allowance=(2,15) if a.pilot else (8,30)
    plan=[]
    for i in range(1,2 if a.pilot else 6):
        jobs=[dict(id=f'c{r}_r{i}',rep=i,rate=r,arms=('old,new' if (i+j)%2 else 'new,old')) for j,r in enumerate(rates)]
        random.Random(821100+i).shuffle(jobs)
        plan+=jobs
    params=dict(seconds=secs,allowance=allowance,replicas=7,batch=16,arms=['old','new'],jobs=plan,
       source={name:m.sha(v.encode('utf8')) for name,v in raw.items()},driver=m.sha(Path(__file__).read_bytes()))
    if a.resume:m.check(json.loads((out/'plan.json').read_bytes())==params,'design drift')
    else:
        out.mkdir(parents=True,exist_ok=False)
        (out/'plan.json').write_text(json.dumps(params,indent=2)+'\n',encoding='utf8')
    saved=out/'pairs.ndjson'
    done=[json.loads(x)['job'] for x in saved.read_text().splitlines()] if saved.exists() else []
    m.check(done==plan[:len(done)],'completion prefix')
    for job in plan[len(done):]:do_pair(job,raw,out,secs,allowance)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('--archive',type=Path,default=Path('xuzhe-TDSC_260810_[expri]/release/reproducibility/Docket_Reproducibility_Package.zip'))
    p.add_argument('--pilot',action='store_true');p.add_argument('--resume',action='store_true')
    run(p.parse_args())
