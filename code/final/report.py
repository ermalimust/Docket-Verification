"""Report paired telemetry without confusing independent networks and requests.
No generation, clock or data mutation. Compare on-disk evidence by default.
"""
from pathlib import Path
import json,csv
from evaluate import rng,need,emit
here=Path(__file__).resolve().parent
base=here.parents[1]/'evidence/final'
def get(f):return json.loads(f.read_bytes())
def val(x):
    if x=='':return None
    if x in 'PADT'and len(x)==1:return x
    return float(x) if '.'in x or 'e' in x.lower()else int(x)
def load(f):
    with f.open(encoding='utf8',newline='')as s:return [{k:val(x)for k,x in r.items()}for r in csv.DictReader(s)]
def diff(x,y):
    need(len(x)==len(y),'unbalanced')
    d=[b-a for a,b in zip(x,y) if a is not None and b is not None]
    return dict(change=rng(d),relative_pct=rng([(b/a-1)*100 for a,b in zip(x,y) if a and b is not None]),
                lower=sum(k<0 for k in d),higher=sum(k>0 for k in d),pairs=len(d))
def analyze(folder,root=base):
    p=root/folder;r=load(p/'runs.csv');plan=get(p/'plan.json')
    rates=sorted({v[1]for v in plan['order']});arms='PADT'
    reps=sorted({v[0]for v in plan['order']});byarm=[];cross=[]
    ix={(v['rep'],v['rate'],v['arm']):v for v in r}
    need(len(ix)==len(r),'duplicate study cells')
    entries=[]
    for j in reps:
        for rate in rates:
            aa=[a for jj,rr,a,_ in plan['order']if jj==j and rr==rate]
            need(len(aa)==4 and set(aa)==set(arms),'unbalanced arm assignment')
            for pos,a in enumerate(aa,1):
                if (j,rate,a)not in ix:continue
                v=ix[j,rate,a];n=v['planned']
                need(v['sent']+v['unissued']==n and v['ok']+v['unknown']+v['rejected']==v['sent'],'submission categories')
                need(v['observed']==v['ok']-v['ok_missing']+v['unknown_seen']==v['by']+v['after_window'],'outcome categories')
                need(round(v['by']/v['seconds'],6)==v['observed_s'],'window arithmetic')
                v['position']=pos
                v['observed_pct']=100*v['by']/n if n else None
                v['sent_pct']=100*v['sent']/n if n else None
                v['coverage_pct']=100*v['observed']/n if n else None
                v['pending_delta']=v['ok_waiting']-v['ok_waiting_mid']
                v['p50_shift_ms']=v['late_p50']-v['early_p50'] if v['early_p50']is not None and v['late_p50']is not None else None
                entries.append(v)
    need(len(entries)==len(r),'unexpected entry')
    fields=['observed_s','blocks_s','p50_ms','p95_ms','p99_ms','scheduled_p99_ms','all_p99_ms','dispatch_s','accepted_s','sent_pct','observed_pct','coverage_pct',
            'ok_waiting','ok_waiting_first','ok_waiting_mid','ok_waiting_third','pending_delta','p50_shift_ms','early_p50','late_p50',
            'max_lag_ms','dispatch_lag_ms','last_event','interval_ms','block_bytes','path_bytes','marker_bytes']
    totals='planned sent unissued ok ok_by unknown unknown_seen rejected by observed ok_missing after_window commits late_rounds queries_failed comparisons matches'.split()
    for rate in rates:
        for arm in arms:
            obs=[v for v in entries if v['arm']==arm and v['rate']==rate]
            need(obs,'no evidence for an arm')
            b={k:sum(v[k]for v in obs)for k in totals}
            b.update(pending_grew=sum(v['pending_delta']>0 for v in obs),complete=sum(v['observed']==v['planned']for v in obs))
            pos=[sum(v['position']==i for v in obs)for i in range(1,5)]
            byarm.append(dict(rate=rate,arm=arm,networks=len(obs),position_counts=pos,counts=b,
                    values={k:rng([v[k] for v in obs])for k in fields}))
        for a,b in [('P','T'),('P','A'),('A','D'),('D','T')]:
            js=[j for j in reps if (j,rate,a)in ix and(j,rate,b)in ix]
            f={k:diff([ix[j,rate,a][k]for j in js],[ix[j,rate,b][k]for j in js])for k in fields}
            cross.append(dict(rate=rate,base=a,end=b,comparison=f))
    return dict(networks=len(r),across={k:sum(v[k]for v in r)for k in totals},by_arm=byarm,within_pairs=cross)
def check(write=False,root=base):
    tag='comparisons.json'
    result={k:analyze(k,root)for k in ('main','long')}
    emit(root,tag,(json.dumps(result,indent=1,allow_nan=False)+'\n').encode(),write)
    print('Exact workload counts, independent arms and paired changes', {k:v['networks']for k,v in result.items()})
if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--write',action='store_true')
    p.add_argument('--root',type=Path,default=base,help='directory containing main and long')
    a=p.parse_args();check(a.write,a.root.resolve())
