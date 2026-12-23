"""Rebuild the short/sustained tables from paired per-height evidence.
Python 3.10+, standard library only. Run from any directory.
"""
from pathlib import Path
import argparse, collections, gzip, csv, io, hashlib, json, itertools, math, random
import statistics as st
root=Path(__file__).resolve().parents[1]
def sha(b):return hashlib.sha256(b).hexdigest()
def ensure(ok,what):
    if not ok:raise ValueError(what)
def q(x,p):
    a=sorted(v for v in x if v is not None)
    return a[math.ceil(p*len(a))-1] if a else None
def filecsv(rows,p):
    with p.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0])
        w.writeheader();w.writerows(rows)
def interval(values,label):
    rng=random.Random(sha(label.encode()))
    vals=[st.median(rng.choices(values,k=len(values))) for _ in range(2000)]
    return [q(vals,.025),q(vals,.975)]
def trace(f,record):
    a=record['audit']
    head=f.readline().decode().strip()
    ensure(head=='# '+record['case_id']+' '+a['arm'],'trace boundary '+head)
    raw=b''.join(f.readline() for _ in range(a['end']+1))
    ensure(sha(raw)==a['sample_hash'],'trace checksum '+head)
    arr=list(csv.DictReader(io.StringIO(raw.decode())))
    ensure([int(x['height']) for x in arr]==list(range(1,a['end']+1)),'sequence')
    ensure(len(arr)*record['n']==a['received'],'replica count')
    cols=['proposer','round','proposal_digest','state_root']
    order=['|'.join(t[c] for c in cols) for t in arr]
    ensure(sha('\n'.join(order).encode())==a['trace'],'history checksum')
    ensure(a['arm']=='old' or (a['readbacks']==a['received'] and a['images']==1 and a['overdue']==0 and a['sticky']==0),'readback')
    section=arr[a['start']-1:]
    nobs=[int(x['observations']) for x in section]
    ensure(a['missing']==sum(record['n']-v for v in nobs),'sample count')
    ensure(a['partial']==sum(v<record['n'] for v in nobs),'partial heights')
    measured=[float(t['latency_ms']) for t in section if t['latency_ms']]
    ensure(len(measured)==a['measured'] and min(measured)>=0,'timer series')
    ensure([q(measured,p) for p in (.5,.95,.99,.999,1)]==[a[k] for k in ('p50','p95','p99','p999','max')],'quantiles')
    ensure(a['timeout_heights']==sum(int(t['round'])!=0 for t in arr),'round count')
    if 'commit_success' in record:
        ensure((len(arr)==2)==record['commit_success'],'short outcome')
        for i,e in enumerate(arr,1):
            ensure(e['state_root']==record[f'height_{i}_state_root'],'state root')
            ensure((float(e['latency_ms']) if e['latency_ms'] else None)==a['h'+str(i)],'height time')
    else:
        batch=record['batch']
        ensure(all(int(x['items'])==batch for x in arr),'batch')
        elapsed=int(section[-1]['v1_ms'])-int(section[0]['v1_ms'])
        consumed=sum(int(x['items']) for x in section[1:])
        t=record['throughput']
        ensure(t['steady_span_ms']==elapsed and elapsed>0,'elapsed')
        ensure(t['consumed_nullifiers']==batch*len(arr) and consumed==a['first_rate_items'],'credits')
        ensure(math.isclose(t['work_admissions_per_s'],1000*consumed/elapsed),'work rate')
        ensure(math.isclose(t['blocks_per_s'],1000*(len(section)-1)/elapsed),'block rate')
        ensure(record['state_root']==arr[-1]['state_root'],'terminal root')
        ensure(a['measured']==record['measured_heights'] and all(record['latency_ms'][k]==a[k] for k in ('p50','p95','p99','p999','max')),'matched height samples')
    return arr
def verify(d,subset):
    plan=json.loads((d/'plan.json').read_text())
    for name,h in plan['sha256'].items():
        p=root/'code'/name
        if not p.exists():p=root/'code/experiments/code/bft_prototype'/name
        ensure(sha(p.read_bytes())==h,'unmatched release '+name)
    allrows=[json.loads(x) for x in (d/'pairs.ndjson').read_text().splitlines() if x.endswith('}')]
    if subset:allrows=allrows[:368]
    ensure(len(allrows)==(368 if subset else 464),'pair count')
    ensure(len({r['job']['id'] for r in allrows})==len(allrows),'duplicates')
    summary=collections.defaultdict(collections.Counter)
    perpair=[]
    with gzip.open(d/'traces.csv.gz','rb') as f:
        for job,r in zip(plan['cases'],allrows):
            ensure(job==r['job'],'plan')
            g=job['campaign']
            storage=summary['short' if g in ('pilot','main','ablation','scale') else g]
            obs={}
            ensure([e['audit']['arm'] for e in r['rows']]==job['arms'].split(','),'order')
            for e in r['rows']:
                ensure(e['case_id']==job['id'],'id')
                arm=e['audit']['arm'];obs[arm]=trace(f,e)
                for v in ('missing','partial','received','readbacks','overdue','retries','sticky','errors','timeout_heights'):
                    storage[arm+'_'+v]+=e['audit'][v]
            x,y=r['rows']
            ensure(x['authorization_hash']==y['authorization_hash'],'authorization')
            left,right=obs['old'],obs['new']
            ensure(len(left)==len(right),'commit counts')
            if 'commit_success' in x:
                ensure(x['commit_success']==y['commit_success']==('B3_NO_TIMEOUT' not in x['strategy'] or x['scenario']!='TOP_SILENT'),'outcome')
                storage['success']+=x['commit_success']
                storage['silent_recovery']+=x['commit_success'] and x['scenario']=='TOP_SILENT'
            diffs={k:sum(i[k]!=j[k] for i,j in zip(left,right)) for k in ('round','proposal_digest','proposer','state_root','items')}
            ensure(r['match']==(sum(diffs.values())==0),'recorded comparison')
            storage.update(diffs)
            storage['pairs']+=1
            storage['comparable_heights']+=len(left)
            storage['identical_traces']+=int(r['match'])
            perpair.append(dict(id=job['id'],old_first=job['arms'].startswith('old'),heights=len(left),**diffs))
        if not subset:ensure(f.read(1)==b'','extra samples')
    return allrows,summary,perpair
def build(rows,report):
    groups=collections.defaultdict(list)
    for row in rows:
        v={x['audit']['arm']:x for x in row['rows']};x=v['old'];g=row['job']['campaign']
        groups[(g,x['strategy'],x['network'],x.get('scenario',''),x['n'],x.get('batch',0))].append(v)
    result=[]
    for key,entries in sorted(groups.items()):
        g,b,net,s,n,batch=key
        short=g in ['pilot','ablation','main','scale']
        measures=['h1','h2'] if short else ['p50','p95','p99','p999','max','blocks_per_s','work_admissions_per_s','bytesJournal','maxImage']
        for m in measures:
            info=dict(campaign=g,strategy=b,network=net,scenario=s,n=n,batch=batch,metric=m)
            def lookup(v):
                if m in ['blocks_per_s','work_admissions_per_s']:return v['throughput'][m]
                return v['audit'].get(m)
            items=[(lookup(v['old']),lookup(v['new'])) for v in entries]
            valid=[(a,b) for a,b in items if a is not None and b is not None]
            info.update(planned=len(items),paired=len(valid))
            stats={}
            for k in ['old','new']:
                subset=[lookup(v[k]) for v in entries if lookup(v[k]) is not None]
                stats[k+'_n']=len(subset)
                for label,func in [('median',st.median),('min',min),('max',max),('p95',lambda a:q(a,.95)),('p99',lambda a:q(a,.99))]:
                    stats[k+'_'+label]=func(subset) if subset else None
            dif=[b-a for a,b in valid]
            r=[100*(b/a-1) for a,b in valid if a>0]
            lo,hi=interval(dif,str(key)+m) if len(dif)>=10 else (None,None)
            info.update(**stats,diff_median=st.median(dif) if dif else None,paired_ci_low=lo,paired_ci_high=hi,
                  pct_median=st.median(r) if r else None,pct_min=min(r) if r else None,pct_max=max(r) if r else None)
            result.append(info)
    filecsv([x for x in result if x['metric'] in ('h1','h2')],report/'short.csv')
    long=[x for x in result if x['metric'] not in ('h1','h2')]
    if long:filecsv(long,report/'sustained.csv')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--dir',type=Path,default=root/'evidence/matrix')
    p.add_argument('--short',action='store_true')
    args=p.parse_args()
    rows,summary,perpair=verify(args.dir,args.short)
    out=root/'evidence/tables'
    out.mkdir(parents=True,exist_ok=True)
    filecsv(perpair,out/'pair_differences.csv')
    build(rows,out)
    (out/'verification.json').write_text(json.dumps(summary,indent=2)+'\n')
    print(json.dumps(summary))
