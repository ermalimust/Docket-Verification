"""Recompute the extended live-client test and the four observation windows.
The independent units are four old/new pairs at each load, not individual requests.
"""
import json,csv,statistics as st
from collections import Counter
from check_clients import ROOT,require,read_csv,q,digest,export,arm
d=ROOT/'evidence/extended'
def load(p):return json.loads(p.read_bytes())
def do():
    p=load(d/'plan.json')
    base=load(ROOT/'evidence/clients/plan.json')
    seen=[json.loads(x) for x in (d/'pairs.ndjson').read_text().splitlines()]
    require([t['job'] for t in seen]==p['jobs'] and len(seen)==8,'missing job')
    require((p['seconds'],p['allowance'],p['replicas'],p['batch'],p['arms'])==(32,45,7,16,['old','new']),'design')
    require(digest((ROOT/'code/extended.py').read_bytes())==p['driver'],'long driver fingerprint')
    require(digest((ROOT/'code/clients.py').read_bytes())==p['sampler']==base['driver'],'sampler drift')
    require(p['source']==base['source'],'driver template or source changed')
    for k,s in p['scripts'].items():require(digest((ROOT/'code'/k).read_bytes())==s,'source changed '+k)
    require(Counter((x['rate'],x['rep']) for x in p['jobs'])==Counter((r,i) for r in [100,200] for i in range(1,5)),'design cells')
    require(Counter((x['rate'],x['arms']) for x in p['jobs'])==Counter({(r,a):2 for r in [100,200] for a in ['old,new','new,old']}),'treatment order')
    raw=[];parts=[];comparisons=[];summary=[]
    for pair in seen:
        v,w=pair['rows'];j=pair['job']
        require(v['input_hash']==w['input_hash'] and v['auth']==w['auth'],'inputs or test identity')
        require(v['arm']+','+w['arm']==j['arms'],'arm order')
        within={}
        for sm in [v,w]:
            r=arm(d,p,j,sm)
            within[r['arm']]=r
            shots=read_csv(d,j['id'],'shots',sm)
            due=0
            for part in range(1,5):
                lo=(part-1)*8000;end=part*8000
                # Windows are determined by scheduled release, even for late dispatches.
                block=[a for a in shots if lo<=float(a['target_ms'])<end]
                observed=[a for a in shots if a['observed_ms'] and float(a['observed_ms'])<=end]
                launched=[a for a in shots if float(a['dispatch_ms'])<=end]
                require(len(block)==8*j['rate'],'release coverage')
                lat=[float(a['latency_ms']) for a in block if a['observed_ms']]
                delay=[round(float(a['dispatch_ms'])-float(a['target_ms']),3) for a in block]
                window=dict(id=r['id'],rate=r['rate'],rep=r['rep'],arm=r['arm'],window=part,end_s=8*part,
                  planned=len(block),n_observed=len(lat),p50=q(lat,.5),p95=q(lat,.95),p99=q(lat,.99),at_1s=sum(x<=1000 for x in lat),
                  through_end=len(observed),seen_in_interval=len(observed)-due,observations_s=(len(observed)-due)/8,
                  dispatched_by_end=len(launched),pending=len(launched)-len(observed),lag_max=max(delay))
                # An item precisely on a boundary can belong to the following cohort.
                require(window['pending']>=0 and window['observations_s']>=0,'negative count')
                parts.append(window)
                due=len(observed)
                if part in (1,4):
                    for k in ['p50','p99','pending','at_1s']:r[k+'_'+str(part)]=window[k]
            require(due==r['by_deadline'] and window['pending']+r['items']-r['by_target']==r['pending'],'end count')
            scored=[z for z in parts if z['id']==r['id'] and z['arm']==r['arm']]
            require(sum(z['at_1s'] for z in scored)==r['at_1s'] and sum(z['n_observed'] for z in scored)==r['final'],'sums')
            r['last_minus_first_p99_ms']=round(r['p99_4']-r['p99_1'],3) if r['p99_4']!=None and r['p99_1']!=None else None
            r['observed_after_window_s']=round(max(0,(r['last_observation_ms'] or 0)/1000-32),6)
            raw.append(r)
        z=dict(id=j['id'],rate=j['rate'],rep=j['rep'],arms=j['arms'])
        for k in ['by_target','by_deadline','observed_rate','p50','p95','p99','p99_1','p99_4','at_1s','pending_4','observed_after_window_s']:
            l=within['old'][k];r=within['new'][k]
            z[k+'_diff']=round(r-l,6) if None not in [r,l] else None
        comparisons.append(z)
    for rate in [100,200]:
        cmp=[x for x in comparisons if x['rate']==rate]
        for name in ['old','new']:
            a=[x for x in raw if x['rate']==rate and x['arm']==name]
            entry=dict(rate=rate,arm=name,runs=len(a))
            for k in ['items','by_target','ack','by_deadline','final','common_accepted','after_allowance','at_1s','at_5s','round_changes','delivery_exceptions']:
                entry[k]=sum(r[k] for r in a)
            def stats(data,k,col):
                x=[t[k] for t in data if t[k]!=None]
                for func in [st.median,min,max]:entry[col+'_'+func.__name__]=func(x) if x else None
            for k in ['p50','p95','p99','observed_rate','last_minus_first_p99_ms','observed_after_window_s','lag_max']:
                stats(a,k,k)
            for part in range(1,5):
                temp=[x for x in parts if x['rate']==rate and x['arm']==name and x['window']==part]
                require(len(temp)==4,'cohort size')
                for k in ['p99','pending','observations_s']:stats(temp,k,k+'_'+str(part))
            for k in ['p99','p99_4','observed_rate','at_1s','pending_4']:
                stats(cmp,k+'_diff','paired_'+k)
            summary.append(entry)
            print(rate,name,'total/by deadline/final/within 1s',*[entry[k] for k in ['items','by_deadline','final','at_1s']])
            print('medians',*[entry[k+'_median'] for k in ['p99','observed_rate','p99_1','p99_2','p99_3','p99_4','pending_4','paired_p99','paired_observed_rate']])
    for file,rows in [('extended_runs',raw),('extended_windows',parts),('extended_pairs',comparisons),('extended',summary)]:
        export(ROOT/'evidence/tables'/(file+'.csv'),rows)
if __name__=='__main__':do()
