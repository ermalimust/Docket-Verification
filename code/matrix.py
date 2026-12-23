"""Run the original short and sustained grids on matched, local pairs.

Only the reviewed release is accepted as baseline. Fresh ephemeral test keys
are shared by the two arms of a pair, never across pairs. Output rows contain
aggregate measurements and public fingerprints only. No existing node is used.
"""
from pathlib import Path
from contextlib import ExitStack
from itertools import product
import hashlib, os, tempfile, json, gzip, zipfile, subprocess, socket, shutil, sys
import platform, time, argparse, random, re
SRC = Path(__file__).resolve().parent
def check(ok,msg):
    if not ok: raise RuntimeError(msg)
def sha(b): return hashlib.sha256(b).hexdigest()
def emit(row): print(json.dumps(row,separators=(',',':')),flush=True)
def append(p,row):
    with p.open('a',encoding='utf8') as f:f.write(json.dumps(row,separators=(',',':'))+'\n')
def once(s,a,b):
    check(s.count(a)==1, 'source drift '+a)
    return s.replace(a,b)
def observe(s):
    return once(s,'event("COMMITTED", {','''event("COMMITTED", {
    audit_elapsed: started === undefined ? null : metrics.commit_latencies_ms.at(-1),
    audit_items: proposal.body.work_admissions.length,''')
def instrument(s,sustained):
    s=s.split('const pending = expandCases()')[0]
    s=once(s,'runCase(caseSpec, ordinal)','runCase(caseSpec, ordinal, validators, policy, arm)')
    s=s[:s.index('  const validators = Array.from')] + s[s.index('  const genesis = createGenesis'):]
    s=once(s,'path.join(runsDir, caseSpec.case_id)','path.join(runsDir, arm, caseSpec.case_id)')
    s=once(s,'"bft_prototype", "replica.mjs"','"bft_prototype", arm + ".mjs"')
    s=once(s,'}, 1500);','}, 1500).unref();')
    s=once(s,'      windowsHide: true\n    }));','      windowsHide: true\n    }));\n    fs.closeSync(stdout);fs.closeSync(stderr);')
    if sustained:
        # Both endpoints are observed after a block commits. Only the
        # batches strictly after the first event are inside this interval.
        s=once(s,'(consumedNullifiers / spanMs) * 1000','(events.length - 1) * caseSpec.batch * 1000 / spanMs')
        s=once(s,'work).catch(() => null)','work)')
        # Do not attach latency samples to heights by their array position.
        j=s.index('  // Per-height latency:')
        k=s.index('  // Throughput from v1',j)
        s=s[:j]+'''  // Only compare samples from the same committed height.
  const byH=new Map();
  for (const d of Object.values(dataDirs)) {
    for(const x of fs.readFileSync(path.join(d,"events.ndjson"),"utf8").trim().split(/\\r?\\n/).map(JSON.parse)){
      const h=Number(x.height);
      if(x.type!=="COMMITTED" || h<=campaign.warmup_heights || !Number.isFinite(x.audit_elapsed))continue;
      if(!byH.has(h))byH.set(h,[]);
      byH.get(h).push(x.audit_elapsed);
    }
  }
  const perHeightLatency=[...byH.values()].map(median);
'''+s[k:]
        s=once(s,'rc7-sustained-cell-1','resub-sustained-pair-v1')
    else:s=once(s,'rc7-measurement-cell-1','resub-short-pair-v1')
    return s+'\n'+(SRC/'matrix.mjs').read_text(encoding='utf8')
def campaign(spec,camp,sustained):
    c=spec['campaigns'][camp]
    counter=0
    if sustained:
        strats=['B4_FULL'] if camp=='curve' else ['B0_NATIVE','B4_FULL']
        factors=c.get('batch_sweep',[0])
    else:strats=c['strategies'];factors=c['scenarios']
    enumerator=product(c['n'],strats,c['networks'],factors,range(1,c['replicates']+1))
    for o,(n,strategy,net,x,rep) in enumerate(enumerator,1):
        nm=f'b{x}' if sustained else x
        key=f'{camp}-n{n}-{strategy}-{net}-{nm}-r{rep:02d}'
        yield dict(campaign=camp,ordinal=o,id=key,n=n,prior_work=counter,
            arms="old,new" if (rep + (camp=='pilot' and o)) % 2 else "new,old")
        if sustained:counter+=x*(c['warmup_heights']+c['heights']+5)
def do_pair(job,out,data,runner,spec,sustained):
    with tempfile.TemporaryDirectory(prefix='pair_') as tmp:
        check('onedrive' not in tmp.lower(),'temporary directory must be local')
        wd=Path(tmp).resolve()
        with ExitStack() as stack:
            for i in range(job['n']):
                s=stack.enter_context(socket.socket())
                s.bind(('127.0.0.1',(19400 if sustained else 19300)+i))
        ex=wd/'experiments'
        shutil.copytree(SRC/'experiments/code',ex/'code')
        (ex/'runners').mkdir()
        (ex/'configs/experiments').mkdir(parents=True)
        for k,b in data.items():
            p=ex/k
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(b)
        (ex/'configs/experiments'/('SUSTAINED_SPEC.json' if sustained else 'MEASUREMENT_SPEC.json')).write_text(json.dumps(spec),encoding='utf8')
        (ex/'runners/matrix_run.mjs').write_text(runner,encoding='utf8')
        localenv=env|dict(CASE_ID=job['id'],PRIOR_WORK=str(job['prior_work']),ORDINAL=str(job['ordinal']),ARMS=job['arms'])
        start=time.monotonic()
        r=subprocess.run([node,'experiments/runners/matrix_run.mjs','--campaign',job['campaign']],cwd=wd,env=localenv,
                            capture_output=True,encoding='utf8',errors='replace')
        if r.returncode:
            # Keep operational evidence without copying configs, logs or signed objects.
            events={}
            for p in wd.rglob('events.ndjson'):
                rows=[json.loads(x) for x in p.read_text(encoding='utf8').splitlines() if x.strip().endswith('}')]
                events[p.parents[2].name+'-'+p.parent.name]={
                    'height':max([int(t['height']) for t in rows if t['type']=='COMMITTED']or[0]),
                    'last_types':[x['type'] for x in rows[-5:]],
                    'event_codes':[x.get('code') for x in rows if x.get('code')],
                    'errors':[str(x.get("message",""))[:100] for x in rows if 'ERROR' in x['type']][-3:]}
            append(out/'exception.ndjson',dict(job=job,events=events,exit=r.returncode,issue=r.stderr[-900:]))
            raise RuntimeError(r.stderr[-1400:])
        pair=[json.loads(x) for x in (wd/'pair.ndjson').read_text().splitlines()]
        check(len(pair)==2 and [e['audit']['arm'] for e in pair]==job['arms'].split(','),'not a pair')
        tracebytes=[]
        for e in pair:
            a=e['audit']
            raw=(wd/('trace_'+a['arm']+'.csv')).read_bytes()
            check(sha(raw)==a['sample_hash'],'trace checksum')
            tracebytes.append((a['arm'],raw))
        # One gzip member per pair. Each member has a header for each arm.
        with gzip.open(out/'traces.csv.gz','ab',compresslevel=3) as f:
            for arm,raw in tracebytes:
                f.write(('# '+job['id']+' '+arm+'\n').encode()+raw)
        row=dict(job=job,match=pair[0]['audit']['trace']==pair[1]['audit']['trace'],
                 seconds=round(time.monotonic()-start,3),rows=pair)
        append(out/'pairs.ndjson',row)
        return row
def go(args):
    out=args.out
    arc=args.archive
    check(sha(arc.read_bytes())=='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f','archive')
    with zipfile.ZipFile(arc) as z:
        def read(name):return z.read('experiments/'+name).decode('utf-8-sig').replace('\r','')
        data={'code/bft_prototype/old.mjs':observe(read('code/bft_prototype/replica.mjs')).encode(),
              'code/bft_prototype/new.mjs':observe((SRC/'experiments/code/bft_prototype/replica.mjs').read_text(encoding='utf8')).encode(),
              'runners/control_auth.mjs':read('runners/control_auth.mjs').encode()}
        for name in ['code/reference_model/reference_model.mjs','code/common/canonical_json.mjs','code/bft_prototype/network_crypto.mjs']:
            check(read(name)==(SRC/'experiments'/name).read_text(encoding='utf-8-sig'),'shared source '+name)
        short=json.loads(read('configs/experiments/MEASUREMENT_SPEC.json'))
        sustained=json.loads(read('configs/experiments/SUSTAINED_SPEC.json'))
        sh=instrument(read('runners/run_measurement_campaign.mjs'),False)
        su=instrument(read('runners/run_sustained_campaign.mjs'),True)
    names=['pilot','main','ablation','scale','tail','curve','deeptail']
    if args.pilot:
        names=['pilot','tail','curve']
        for n in names[1:]:
            sustained['campaigns'][n].update(n=[4],networks=['LAN'],heights=8,warmup_heights=2,replicates=1)
        sustained['campaigns']['curve']['batch_sweep']=[2]
    plan=[]
    for camp in names:
        a=camp in names[-3:] if not args.pilot else camp!='pilot'
        jobs=list(campaign(sustained if a else short,camp,a))
        if args.pilot and camp=='pilot':jobs=jobs[0:1]+jobs[-1:]
        random.Random(20261220+len(plan)).shuffle(jobs)
        plan+=jobs
    if not args.pilot:check(len(plan)==464,'case list')
    script_hashes={p.name:sha(p.read_bytes()) for p in [Path(__file__),SRC/'matrix.mjs',
        SRC/'experiments/code/bft_prototype/replica.mjs',SRC/'experiments/code/bft_prototype/checkpoint.mjs']}
    config=dict(sha256=script_hashes,node=subprocess.check_output([node,'-v'],text=True).strip(),
                system=platform.platform(),python=platform.python_version(),cases=plan)
    if not args.resume:
        out.mkdir(parents=True,exist_ok=False)
        (out/'plan.json').write_text(json.dumps(config,indent=2),encoding='utf8')
    else:
        check(config==json.loads((out/'plan.json').read_text()),'resume plan mismatch')
    done=set()
    if (out/'pairs.ndjson').exists():
        done={json.loads(x)['job']['id'] for x in (out/'pairs.ndjson').read_text().splitlines()}
    emit(dict(pairs=len(plan),complete=len(done),pilot=args.pilot))
    for i,j in enumerate(plan,1):
        if j['id'] in done:continue
        a=j['campaign'] in ['tail','curve','deeptail']
        row=do_pair(j,out,data,su if a else sh,sustained if a else short,a)
        if not row['match'] or i%10==0 or i==len(plan) or args.pilot or i in (1,8,168,248,368,428,446) or a:
            emit(dict(i=i,key=j['id'],match=row['match'],seconds=row['seconds'],
                      sample=[(r['audit']['arm'],r['audit']['p50'],r['audit']['missing'],r['audit']['retries']) for r in row['rows']]))
if __name__=='__main__':
    node=shutil.which('node.exe') or shutil.which('node')
    env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
    parser=argparse.ArgumentParser()
    parser.add_argument('out',type=Path)
    parser.add_argument('--archive',type=Path,default=Path('xuzhe-TDSC_260810_[expri]/release/reproducibility/Docket_Reproducibility_Package.zip'))
    parser.add_argument('--pilot',action='store_true')
    parser.add_argument('--resume',action='store_true')
    go(parser.parse_args())
