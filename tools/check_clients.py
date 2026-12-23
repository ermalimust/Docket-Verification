"""Recompute paired client-facing summaries independently from request observations.
No private test identity or RPC is needed to check the saved data.
"""
import argparse,csv,json,math,statistics as st,hashlib,random,re
from collections import Counter,defaultdict
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def require(cond,what):
    if not cond:raise ValueError(what)
def q(data,p):
    return sorted(data)[math.ceil(p*len(data))-1] if data else None
def digest(b):return hashlib.sha256(b).hexdigest()
def read_csv(d,key,label,sm):
    f=d/f"{key}_{sm['arm']}_{label}.csv"
    require(digest(f.read_bytes())==sm[label+'_checksum'],str(f))
    with f.open(encoding='utf-8-sig',newline='') as src:return list(csv.DictReader(src))
def export(path,rows):
    with path.open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
def arm(d,plan,j,sm):
    name=j['id']
    shots,blocks=[read_csv(d,name,key,sm) for key in ['shots','prefix']]
    n=plan['replicas'];end=plan['seconds']*1000;late=end+1000*plan['allowance']
    require(sm['rate']==j['rate'] and sm['rep']==j['rep'] and sm['seconds']==plan['seconds'] and sm['allowance']==plan['allowance'],'settings')
    require(sm['items']==len(shots)==j['rate']*plan['seconds'],'offered requests')
    require(len(sm['post'])==n and {r['replica'] for r in sm['post']}=={'v'+str(i+1) for i in range(n)},'replicas')
    require(min(r['height'] for r in sm['post'])==sm['common']>=sm['beginHeight']>=5,'common prefix')
    require(max(r['height'] for r in sm['post'])==sm['maximum']==len(blocks),'max')
    require(sm['beginHeight']<=sm['tip']<=sm['maximum'] and sm['polls']>0,'last observation')
    included=Counter();lag=[];lat=[];due=ack=ok=ontime=0;last=-1;completed=[];acktimes=[]
    for i,r in enumerate(shots):
        require(int(r['index'])==i and int(r['recipient'])==1+i%n,'sequence or recipient')
        target=float(r['target_ms']);sent=float(r['dispatch_ms']);arrive=float(r['ack_ms'])
        require(abs(target-1000*i/j['rate'])<=.00051 and sent>=target and sent>=last and arrive>=sent,'times')
        last=sent;lag.append(round(sent-target,3));ontime+=sent<=end
        require(r['status'] in {'ok','declined','no_ack'},'submission status')
        ack+=r['status']=='ok'
        if r['status']=='ok':acktimes.append(arrive-sent)
        if r['observed_ms']:
            t=float(r['observed_ms']);duration=float(r['latency_ms']);h=int(r['height'])
            require(sent<=t<=sm['lastPoll']<=late and math.isclose(duration,t-sent,abs_tol=.0001),'observation')
            require(sm['beginHeight']<h<=sm['tip'],'height observed')
            completed.append(t);included[h]+=1;lat.append(duration)
            ok+=1;due+=t<=end
        else:require(not r['latency_ms'] and not r['height'],'missing')
    require(ontime==sm['by_target'] and due==sm['by_deadline'] and len(shots)-due==sm['pending'],'cutoff')
    require(ack==sm['ack'] and ok==sm['final'] and len(shots)-ok==sm['after_allowance'],'final accounting')
    require(due/plan['seconds']==sm['observed_rate'],'rate')
    require([q(lat,x) for x in (.5,.95,.99)]==[sm[k] for k in ('p50','p95','p99')],'client quantiles')
    require(q(lag,.99)==sm['lag_p99'] and max(lag)==sm['lag_max'],'dispatch lag')
    total=[0]
    for h,b in enumerate(blocks,1):
        require(int(b['height'])==h and int(b['replicas'])==sum(r['height']>=h for r in sm['post']),'block count')
        require(re.fullmatch('[0-9a-f]{64}',b['root']) and re.fullmatch('[0-9a-f]{64}',b['digest']),'fingerprints')
        require(b['author'] in {'v'+str(i+1) for i in range(n)} and int(b['round'])>=0,'id or round')
        require(0<=int(b['items'])<=plan['batch'],'capacity')
        if h<=sm['tip']:require(included[h]==int(b['items']),'height/observation mismatch')
        total.append(total[-1]+int(b['items']))
    require(all(r['accepted']==total[r['height']] for r in sm['post']),'disk accounting')
    require(next(r['height'] for r in sm['post'] if r['replica']=='v1')>=sm['tip'],'observer height')
    require(sum(int(b['round'])>0 for b in blocks)==sm['round_changes'],'rounds')
    require(total[-1]<=len(shots),'too many items')
    return dict(id=name,**{k:sm[k] for k in ['rate','rep','arm','items','by_target','ack','by_deadline','pending','observed_rate','final','after_allowance','p50','p95','p99','lag_p99','lag_max','common','maximum','tip','polls','round_changes']},
        common_accepted=total[sm['common']],max_accepted=total[-1],ack_p99_ms=round(q(acktimes,.99),3) if acktimes else None,
        last_observation_ms=max(completed) if completed else None,delivery_exceptions=sum(sm['causes'].values()),
        observed_fraction=ok/len(shots),cutoff_fraction=due/len(shots),
        observed_goodput_final=ok*1000/max(end,max(completed)) if completed else 0,
        at_1s=sum(t<=1000 for t in lat),at_5s=sum(t<=5000 for t in lat))
def run(a):
    d=a.directory
    p=json.loads((d/'plan.json').read_bytes())
    rows=[json.loads(line) for line in (d/'pairs.ndjson').read_text().splitlines()]
    require(p['driver']==digest((ROOT/'code/clients.py').read_bytes()),'driver drift')
    require(p['replicas']==7 and p['batch']==16 and p['arms']==['old','new'],'design')
    require([r['job'] for r in rows]==p['jobs'] and len(set(x['id'] for x in p['jobs']))==len(rows),'plan or missing job')
    rates=[10,400] if a.pilot else [10,25,50,100,200,400];reps=1 if a.pilot else 5
    require(Counter((x['rate'],x['rep']) for x in p['jobs'])==Counter((r,k+1) for r in rates for k in range(reps)),'factorial coverage')
    require((p['seconds'],p['allowance'])==((2,15) if a.pilot else (8,30)),'windows')
    raw=[];pairs=[];per=defaultdict(list)
    for r in rows:
        x,y=r['rows'];job=r['job']
        require(x['arm']+','+y['arm']==job['arms'],'order')
        require(x['input_hash']==y['input_hash'] and x['auth']==y['auth'],'matching')
        t={v['arm']:arm(d,p,job,v) for v in r['rows']};raw+=list(t.values())
        l,r=t['old'],t['new']
        z=dict(id=l['id'],rate=l['rate'],rep=l['rep'],old_first=x['arm']=='old')
        for k in ('by_deadline','observed_rate','p50','p95','p99','lag_p99','after_allowance','at_1s','at_5s'):
            left,right=l[k],r[k]
            z[k+'_diff']=round(right-left,6) if left!=None and right!=None else None
        pairs.append(z);per[l['rate']].append(t)
    summary=[]
    for rate in rates:
        population=per[rate]
        for v in ['old','new']:
            out=dict(rate=rate,arm=v,runs=len(population))
            for key in ('items','by_target','ack','by_deadline','final','after_allowance','common_accepted','round_changes','delivery_exceptions','at_1s','at_5s'):
                out[key]=sum(y[v][key] for y in population)
            for key in ('observed_rate','p50','p95','p99','lag_p99','lag_max','pending','ack_p99_ms','observed_goodput_final','cutoff_fraction'):
                vals=[y[v][key] for y in population if y[v][key]!=None]
                for func in (st.median,min,max):out[key+'_'+func.__name__]=func(vals) if vals else None
            for key in ('observed_rate','p50','p95','p99'):
                vals=[z[key+'_diff'] for z in pairs if z['rate']==rate and z[key+'_diff']!=None]
                for func in (st.median,min,max):out['new_minus_old_'+key+'_'+func.__name__]=func(vals) if vals else None
            summary.append(out)
            print(rate,v,*[out[k] for k in ('items','by_deadline','final','observed_rate_median','p50_median','p95_median','p99_median','lag_max_max','round_changes','delivery_exceptions','new_minus_old_observed_rate_median')])
    if not a.pilot:
        output=ROOT/'evidence/tables';output.mkdir(exist_ok=True,parents=True)
        for key,arr in [('clients',summary),('client_runs',raw),('client_pairs',pairs)]:export(output/(key+'.csv'),arr)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--directory',type=Path,default=ROOT/'evidence/clients')
    p.add_argument('--pilot',action='store_true')
    run(p.parse_args())
