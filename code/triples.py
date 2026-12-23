"""Balanced follow-up. One of each of the six arm orders per workload.
A fresh batch of seven-process fixed and open-loop trials + historical four-process test.
No changes to the drivers or saved results of the original 464 pairs.
From the study root on Windows: python -B revision/code/triples.py NEW_DIR [--pilot|--resume]
"""
from pathlib import Path
from contextlib import redirect_stdout
import argparse,io,gzip,os,json,tempfile,zipfile,subprocess,sys,shutil,platform,random,itertools,time,socket
import clients as c
import regress as r
from guarded_tests import guard,check_files
m=c.m
here=m.SRC
replica='code/bft_prototype/replica.mjs'
labels=('old','new','guard')
workloads=('historical','empty','filled','rate100','rate200')
def arms(program):
    # Apply the identical checks to both revisions. The sampler otherwise stays unchanged.
    r.must(program.count('["old","new"].includes(arm)')==1 and 'arm==="new"' in program,'probe template')
    return program.replace('["old","new"].includes(arm)','["old","new","guard"].includes(arm)').replace('arm==="new"','arm!=="old"')
def inject_guard(fun):
    source=(guard/replica).read_text(encoding='utf8')
    target='  recordCommit({'
    standin='  event("COMMITTED", {'
    t=m.once(source,target,standin)
    return m.once(fun(t),standin,target)
def prepare(pilot=False):
    r.must(r.sha(r.PKG.read_bytes())==r.EXPECTED,'release')
    with zipfile.ZipFile(r.PKG) as z:
        def read(p):return z.read('experiments/'+p).decode('utf-8-sig').replace('\r','')
        spec=json.loads(read('configs/experiments/SUSTAINED_SPEC.json'))
        static={'code/bft_prototype/old.mjs':m.observe(read(replica)),
            'code/bft_prototype/new.mjs':m.observe((here/'experiments'/replica).read_text(encoding='utf8')),
            'code/bft_prototype/guard.mjs':inject_guard(m.observe),
            'runners/control_auth.mjs':read('runners/control_auth.mjs'),
            'runners/triple.mjs':arms(m.instrument(read('runners/run_sustained_campaign.mjs'),True))}
    client=c.prepare(r.PKG)
    client['code/bft_prototype/guard.mjs']=inject_guard(c.instrument)
    client['runners/client.mjs']=arms(client['runners/client.mjs'])
    for k in ['tail','curve']:
        u=spec['campaigns'][k]
        u.update(n=[7],networks=['LAN'],replicates=6)
        if k=='curve':u.update(batch_sweep=[32])
        if pilot:
            u.update(heights=8,warmup_heights=2)
            if k=='curve':u.update(batch_sweep=[3])
    static['configs/experiments/SUSTAINED_SPEC.json']=json.dumps(spec)
    specjobs={i:[v for v in m.campaign(spec,k,True) if 'B4_FULL' in v['id']] for i,k in [('empty','tail'),('filled','curve')]}
    # Fixed in advance. Each arm occurs twice at each position within each workload.
    orders=[','.join(x) for x in itertools.permutations(labels)]
    stream=random.Random(2612211190)
    per={}
    for k in workloads:
        per[k]=orders.copy()
        stream.shuffle(per[k])
    jobs=[]
    for i in range(1,2 if pilot else 7):
        groups=list(workloads)
        stream.shuffle(groups)
        for k in groups:
            if k=='historical' and pilot:continue
            job=dict(id=f'{k}-{i}',workload=k,rep=i,arms=per[k][i-1])
            if k in specjobs:
                entry=specjobs[k][i-1]
                job.update(campaign=entry['campaign'],ordinal=entry['ordinal'],case_id=entry['id'],prior_work=entry['prior_work'])
            elif k.startswith('rate'):job.update(rate=int(k[4:]))
            jobs.append(job)
    def fingerprint(d):return {k:m.sha(v.encode()) for k,v in d.items()}
    plan=dict(pilot=pilot,labels=dict(old='original',new='measured journal',guard='journal plus event guard'),
        jobs=jobs,node=subprocess.check_output([r.node,'-v'],text=True).strip(),os=platform.platform(),python=platform.python_version(),
        seconds=2 if pilot else 32,allowance=15 if pilot else 45,replicas=7,batch=16,archive=r.EXPECTED,
        static=fingerprint(static),client=fingerprint(client),guarded=check_files(),scripts={k:r.sha((here/k).read_bytes())
         for k in ['triples.py','guarded_tests.py','regress.py','matrix.py','matrix.mjs','clients.py','clients.mjs',
                   'experiments/'+replica,'experiments/code/bft_prototype/checkpoint.mjs']})
    return plan,static,client
def run_historical(job):
    out=[]
    for arm in job['arms'].split(','):
        r.COPY=guard if arm=='guard' else here/'experiments'
        log=io.StringIO()
        with r.tempdir() as tmp, redirect_stdout(log):
            r.check_clean(Path(tmp),fixed=arm!='old',pair=job['rep'])
        single,=log.getvalue().splitlines()
        row=json.loads(single)
        row['arm']=arm
        out.append(row)
    return out
def run_fixed(job,pieces,out):
    with r.tempdir() as tmp:
        wd=Path(tmp)
        for start in [19400,19404]:r.ports_free(start)
        ex=wd/'experiments'
        shutil.copytree(here/'experiments/code',ex/'code')
        for k,s in pieces.items():
            f=ex/k;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(s.encode('utf8'))
        env=r.env|dict(CASE_ID=job['case_id'],PRIOR_WORK=str(job['prior_work']),ORDINAL=str(job['ordinal']),ARMS=job['arms'])
        x=subprocess.run([r.node,'experiments/runners/triple.mjs','--campaign',job['campaign']],cwd=wd,env=env,
            capture_output=True,encoding='utf8',errors='replace',timeout=1200)
        if x.returncode:raise RuntimeError(x.stderr[-1050:])
        rows=r.records((wd/'pair.ndjson').read_bytes())
        r.must(len(rows)==3 and len({x['authorization_hash'] for x in rows})==1,'fixed authorization')
        for item in rows:
            a=item['audit']
            name=a['arm']
            raw=(wd/('trace_'+name+'.csv')).read_bytes()
            r.must(r.sha(raw)==a['sample_hash'],'fixed checksum')
            (out/(job['id']+'_'+name+'.csv.gz')).write_bytes(gzip.compress(raw,mtime=0))
            item['arm']=name
        return rows
def run_client(job,pieces,out,plan):
    # client module writes a local summary per arm and independent CSV records.
    with r.tempdir() as tmp:
        wd=Path(tmp)
        c.do_pair(job,pieces,wd,plan['seconds'],plan['allowance'])
        summary,=r.records((wd/'pairs.ndjson').read_bytes())
        rows=summary['rows']
        r.must(len(rows)==3 and len({(x['input_hash'],x['auth']) for x in rows})==1,'all client inputs')
        for f in wd.glob('*.csv'):(out/f.name).write_bytes(f.read_bytes())
        return rows
def execute(dest,pilot,resume):
    plan,static,client=prepare(pilot)
    planfile=dest/'plan.json'
    data=dest/'triples.ndjson'
    if resume:r.must(json.loads(planfile.read_bytes())==plan,'design drift on resume')
    else:
        dest.mkdir(exist_ok=False,parents=True)
        planfile.write_text(json.dumps(plan,indent=2)+'\n',encoding='utf8')
    prev=r.records(data.read_bytes()) if data.exists() else []
    jobs=plan['jobs']
    r.must([p['job'] for p in prev]==jobs[:len(prev)],'prefix')
    for index,j in enumerate(jobs[len(prev):],len(prev)+1):
        r.must(shutil.disk_usage(tempfile.gettempdir()).free>4*1024**3,'temporary space')
        started=time.monotonic()
        k=j['workload']
        try:
            if k=='historical':rows=run_historical(j)
            elif k in ['empty','filled']:rows=run_fixed(j,static,dest)
            else:rows=run_client(j,client,dest,plan)
            r.must([x['arm'] for x in rows]==j['arms'].split(','),'treatment order')
            line=dict(job=j,rows=rows,seconds=round(time.monotonic()-started,2))
            m.append(data,line)
            def result(v):
                if k=='historical':return v['elapsed_ms']
                if k.startswith('rate'):return v['p99']
                return v['audit']['wallSpanMs']
            m.emit(dict(index=index,job=j['id'],seconds=line['seconds'],arm_measure_ms={x['arm']:result(x) for x in rows}))
        except Exception as err:
            m.append(dest/'failure.ndjson',dict(job=j,reason=type(err).__name__,discard_all_arms=True))
            raise
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('--pilot',action='store_true')
    p.add_argument('--resume',action='store_true')
    a=p.parse_args()
    execute(a.out,a.pilot,a.resume)
