"""Six two-profile local comparisons using the pre-existing seven-replica
harness. Constant offered setting, independently generated per-run work.
Do not turn post-shutdown ledger length into a rate.
"""
from pathlib import Path
import json,gzip,hashlib,subprocess,sys,tempfile,statistics,argparse,time,shutil
here=Path(__file__).resolve().parent
reg=here.parent/'region'
sys.path.insert(0,str(reg))
from kit import pilot,read,need
from compact import pack
from evaluate import emit,csvblob,rng

def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def plan():
    order=['GL','LG','LG','GL','GL','LG']
    chosen=[Path(__file__)]
    for sub in [reg,here.parent/'locked'/'experiments',here.parent/'guarded'/'experiments']:
        chosen.extend(f for f in sorted(sub.rglob('*'))if f.suffix in ['.mjs','.py'])
    return dict(arms=[[i,v]for i,s in enumerate(order,1) for v in s],n=7,rate=10,warmup=20,seconds=60,local=True,
      files={p.relative_to(here.parent).as_posix():sha(p)for p in chosen})
def run(folder,scratch):
    pl=plan()
    folder.mkdir(exist_ok=False,parents=True);scratch.mkdir(exist_ok=True,parents=True)
    (folder/'plan.json').write_text(json.dumps(pl,indent=2)+'\n')
    with (folder/'runs.ndjson').open('xb',buffering=0) as buf:
        errors=0
        for rep,profile in pl['arms']:
            name=f'{profile}{rep}.json.gz'
            row=dict(rep=rep,arm=profile,file=name)
            with tempfile.TemporaryDirectory(prefix='gl-',dir=scratch)as w:
                try:
                    need(plan()==pl and shutil.disk_usage(scratch).free>1600000000,'changed sources / disk')
                    out=Path(w)/'run.json.gz'
                    pilot(argparse.Namespace(warmup=20,seconds=60,profile=profile,output=out,scratch=scratch))
                    pack(out,folder/name)
                    row.update(status='ok',sha256=sha(folder/name))
                    y=readrun(folder/name)['results']
                    print(rep,profile,'heights',count(y),'admissions',y['committed_count_boundary']['delta'],flush=True)
                except Exception as e:
                    row.update(status='failed',reason=type(e).__name__);errors+=1
                    print('FAILED',rep,profile,type(e).__name__,str(e)[:150],flush=True)
                buf.write(json.dumps(row).encode()+b'\n')
            if errors>=2:raise RuntimeError('stop to diagnose')
        if errors:raise SystemExit(1)
def readrun(f):return json.loads(gzip.decompress(f.read_bytes()))
def count(d):
    z=d['committed_height_boundary']
    return int(z['end']['minimum'])-int(z['start']['minimum'])
def describe(folder,write=False,node=False):
    pl=read(folder/'plan.json')
    need(pl==plan(),'driver or input files changed')
    logs=list(map(json.loads,(folder/'runs.ndjson').read_bytes().splitlines()))
    need([[r['rep'],r['arm']] for r in logs]==pl['arms'],'missing or out-of-order comparison')
    seen=set();rows=[];sigs=0;heights=0;versions=set()
    for t in logs:
        if t['status']!='ok':continue
        arm=t['arm'];rep=t['rep'];f=folder/t['file']
        need(t['file']==f'{arm}{rep}.json.gz' and t['sha256']==sha(f),'trace')
        raw=readrun(f);v=raw['version'];s=raw['results'];roles=raw['roles']
        versions.add((v['inputs'],v['node']))
        p=s['parameters'];key=raw['genesis']['state_root']
        need(v['profile']==arm and v['local'] and len(roles)==7 and key not in seen,'wrong trial or duplicate genesis')
        seen.add(key)
        need(s['lambda_target']==10 and p['warmup_seconds']==20 and p['measurement_seconds']==60,'protocol')
        dt=s['timing']['measured_span_seconds']
        need(dt>=60,'window too short')
        for a in s['committed_height_boundary'].values():
            vv=[int(k['height'])for k in a['observations']]
            need(len(vv)==7 and min(vv)==int(a['minimum']) and max(vv)==int(a['maximum']),'boundaries')
        h=count(s);l=s['latency_ms'];obs=s['committed_count_boundary']['delta']
        need(obs==s['committed_count_boundary']['end']-s['committed_count_boundary']['start'] and obs/dt==s['goodput_committed_per_s'],'rate')
        checks=sum(len(z['votes']) if isinstance(z['votes'],list) else 0 for r in roles for z in r['log'][1:])
        records=sum(len(r['log'])-1 for r in roles)
        if node:
            w=json.loads(subprocess.check_output(['node',reg/'verify_cell.mjs',f]))
            need(w['entries']==records and w['checked_commit_signatures']==checks and w['observed_delta']==obs,'native replay')
        rows.append(dict(rep=rep,arm=arm,dt=dt,start=s['committed_height_boundary']['start']['minimum'],
            end=s['committed_height_boundary']['end']['minimum'],added=h,block_s=round(h/dt,6),attempted=s['injected'],attempted_s=round(s['injected']/dt,6),
            admitted=obs,admitted_s=round(obs/dt,6),tracers=l['tracers_started'],completed=l['samples'],p99=l['p99'],
            records=records,signatures=checks))
        sigs+=checks;heights+=records
    need(len(versions)==1 and len(seen)==len(rows),'load generator/runtime mismatch')
    groups={a:[u for u in rows if u['arm']==a]for a in 'GL'}
    fields=['block_s','admitted_s','attempted_s','p99']
    pairs=[(g,l)for g in groups['G']for l in groups['L'] if g['rep']==l['rep']]
    report=dict(pairs=len(pairs),attempts=len(logs),completed=len(rows),records=heights,signatures=sigs,
      scope='same rate, independent fresh genesis and arrivals; medians, minima, maxima, and counts',
      groups={a:{k:rng([z[k] for z in vs])for k in fields}for a,vs in groups.items()},
      differences={k:rng([l[k]-g[k]for g,l in pairs if l[k]!=None and g[k]!=None])for k in fields},
      height_rate_pct=rng([100*(l['block_s']/g['block_s']-1) for g,l in pairs]),
      lower=sum(l['block_s']<g['block_s'] for g,l in pairs))
    emit(folder,'summary.json',(json.dumps(report,indent=2)+'\n').encode(),write)
    emit(folder,'runs.csv',csvblob(rows),write)
    print(json.dumps(report))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['run','audit']);p.add_argument('folder',type=Path)
    p.add_argument('--scratch',type=Path);p.add_argument('--write',action='store_true');p.add_argument('--node',action='store_true')
    a=p.parse_args()
    if a.mode=='run':run(a.folder,a.scratch)
    else:describe(a.folder,a.write,a.node)
