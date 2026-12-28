"""Recount both fixed-build local sessions. Python 3.11+, standard library.
With --build, also replay blocks, signatures and the compiled launch defaults.
All work is local. No validators start, no signing key leaves a test directory.
"""
import argparse, csv, gzip, hashlib, io, json, os, statistics, subprocess, sys
from collections import Counter
from fractions import Fraction
from pathlib import Path
A=Path(__file__).resolve().parent
P=A.parent
US=10**6
def require(test,message):
    if not test:raise ValueError(message)
def digest(f):
    with f.open('rb') as src:return hashlib.file_digest(src,'sha256').hexdigest()
def doc(p):return json.loads(p.read_bytes())
def lines(p):return [json.loads(x) for x in p.read_text('utf-8').splitlines() if x.strip()]
def percent(x,n):return round(100*x/n,9)
def quantile(lag,k=99):
    if not lag:return None
    return sorted(lag)[(k*len(lag)+99)//100-1]
def checkclock(src):
    data=doc(src)
    rows=data['observations'];require(len(rows)==63,'timing count')
    fields=('check','prepare','process','finalize')
    fixed=('n','tag','marker','event','journal')
    groups=[]
    for n in (0,16,64,128,256,512,1024):
        entries=[x for x in rows if x['n']==n]
        require(sorted(x['rep']for x in entries)==list(range(1,10)),('timing',n))
        require(all(len({x[k] for x in entries})==1 for k in (*fixed,'state')),'deterministic state')
        r={k:entries[0][k] for k in fixed}
        for k in fields:
            z=sorted(x[k+'_ns'] for x in entries)
            require(z[0]>=0,'nonnegative')
            r[k+'_ms']=[z[i]/US for i in (0,4,8)]
        groups.append(r)
    require(groups==data['summary'],'callback medians and ranges')
    return [[x[k] for k in (*fixed,'state','rep')]for x in rows],groups
def recount(name,source,reported):
    plan=doc(source/'plan.json')
    report=doc(reported)
    require(plan['suite']=='pressure' and plan['mode']=='loopback','scope')
    require(report['campaign']=='pressure' and report['kind']=='loopback','summary')
    jobs=lines(source/'runs.ndjson');begun=lines(source/'started.ndjson')
    require(len(jobs)==len(begun)==len(report['attempts'])==24,'incomplete session')
    agenda=[y for x in plan['plan'] for y in x]
    require([(s['arm'],s['rate'])for s in agenda[:12]]==[(s['arm'],s['rate'])for s in agenda[:11:-1]],'order')
    require([(s['arm'],s['rate'])for s in agenda[:12]]==[(a,r) for r,arms in [(512,'PAT'),(2048,'TPA'),(1024,'ATP'),(4096,'PAT')]for a in arms],'plan order')
    data=[];tot=Counter();digests={};height=0
    for i,(start,job,cell,capture) in enumerate(zip(begun,jobs,agenda,report['attempts'],strict=True),1):
        g=1+(i-1)//12
        require(start.items()<=job.items() and job['index']==capture['index']==i and g==job['group']==capture['group'],'plan position')
        require(cell==job['cell']==capture['cell'] and cell['seconds']==24 and cell['n']==4 and not cell['trace'],'test configuration')
        if g not in digests:digests[g]=digest(source/('input-%d.json.gz'%g))
        require(digests[g]==job['fixture'],'input')
        complete=job['status']=='ok'
        require(complete==bool(capture['completed']),'completion class')
        row=dict(session=name,index=i,group=g,rate=cell['rate'],policy={'P':'Stock','A':'Validate','T':'Work'}[cell['arm']],completed=int(complete))
        if not complete:
            data.append(row)
            continue
        f=(source/job['file']).resolve()
        require(f.parent==source.resolve() and digest(f)==job['sha256'],'record digest')
        with gzip.open(f) as stream:r=json.load(stream)
        require(cell==r['cell'] and r['meta']['timeouts']==plan['timeouts'],'frozen cell')
        n=cell['rate']*24;end=24*US
        R=r['Response'];require(len(R)==n,'schedule length')
        release=[s*US//cell['rate'] for s in range(n)]
        states=Counter();l=[];late=[];all_lags=[];obs={}
        for j,(dispatch,ack,status) in enumerate(R):
            states[status]+=1
            require(status>=-3 and (dispatch<0)==(status==-3),'sender class')
            if dispatch>=0:late.append(dispatch-release[j])
        blocks=nonzero=0;last=-1
        for b in r['Blocks']:
            t=b['Us']
            if t<0:continue
            require(last<=t<=end+25*US,'read timestamp')
            last=t
            if t<=end:
                blocks+=1;nonzero+=int(b['Round']!=0)
            for j in b['Users'] or []:
                require(0<=j<n and j not in obs and 0<=R[j][0]<=t,'read ownership')
                obs[j]=t;l.append(t-R[j][0]);all_lags.append(t-release[j])
        height+=len(r['Blocks'])
        counts=Counter(R[m][2] for m in range(n)if m not in obs)
        win=sum(k<=end for k in obs.values())
        by_2s=sum(k<=2*US for k in all_lags)
        def ms(v):return v/1000 if v is not None else None
        core=dict(planned=n,sent=len(late),unsent=states[-3],positive=states[0],negative=sum(v for k,v in states.items()if k>0),
            rpc=states[-2],transport=states[-1],observed=len(obs),seen_in=win,unseen=n-len(obs),
            acknowledged_unseen=counts[0],blocks=blocks,nonzero=nonzero,verified_height=len(r['Blocks']),
            lag_ms_50=ms(quantile(l,50)),lag_ms_99=ms(quantile(l)),scheduled_ms_99=ms(quantile(all_lags)),late_dispatch_p99_ms=ms(quantile(late)))
        m=capture['metrics']
        for key,value in [*core.items(),('by_2s',by_2s)]:
            require(m[key]==value,('numeric discrepancy',name,i,key,m[key],value))
        require(abs(win/24-m['throughput'])<1e-5,'decimal rate')
        require(job['observed']==len(obs) and job['blocks']==len(r['Blocks']) and counts[-3]==states[-3],'audit extent')
        core.update(rpc_unseen=counts[-2],transport_unseen=counts[-1],negative_unseen=sum(v for k,v in counts.items()if k>0),by_2s=by_2s)
        tot.update({k:v for k,v in core.items() if isinstance(v,int)})
        row.update(core,read_per_s=round(win/24,9),met_pct=percent(by_2s,n));data.append(row)
    require(len(set(digests.values()))==2,'independent inputs')
    native=report['native'];profile=doc(source/'verified.json')
    require(native['runs']==profile['captured']==sum(x['completed'] for x in data) and native['blocks']==height,'run and block totals')
    require(profile['cells']==24 and profile['failed']+profile['captured']==24,'all attempts')
    require(tot['unseen']==sum(tot[k]for k in ['unsent','rpc_unseen','transport_unseen','acknowledged_unseen','negative_unseen']),'unseen partition')
    return data,dict(counts=dict(tot),verified=native),set(digests.values())
def published_controls():
    # Recalculate the paper's examples from the frozen aggregate tables.
    def table(n):
        with (P/'tables'/(n+'.csv')).open(encoding='utf8',newline='')as f:return list(csv.DictReader(f))
    periods=[x for x in table('periods')if x['suite']=='compare' and x['arm']=='work' and x['complete']=='1'and int(x['first'])>1]
    require(len(periods)==12,'complete post-settlement periods')
    runs=[x for x in table('attempts')if x['suite']=='compare']
    require(len(runs)==28 and all(int(x['nonzero'])==0 for x in runs),'round zero')
    def schedule(weights):
        a=list(weights);z=[0]*4;turns=[]
        for _ in range(20):
            z=[x+y for x,y in zip(z,a)]
            w=z.index(max(z));turns.append(w)
            z[w]-=sum(a)
        return turns
    # The favored validator can have any rank. Among the equal workers
    # the smallest address gets the extra turn at every identical reset.
    for favored in range(4):
        s=schedule([40 if i==favored else 24 for i in range(4)])
        require(s.count(favored)==7 and [s.count(i) for i in range(4) if i!=favored]==[5,4,4],'all address ranks')
    example=schedule([24,24,24,40])
    require([example.count(i) for i in range(4)]==[5,4,4,7],'fixed address example')
    by_curve=[];vectors={}
    for r in periods:
        u=list(map(int,r['previous_by_address'].split()))
        w=[16+48*v//max(3,sum(u))for v in u]
        require(w==list(map(int,r['weights'].split())) and min(u)>0,'admitted vector')
        order=schedule(w)
        # Reconstruct the address ordering from the signed experiment genesis.
        import base64
        if r['group'] not in vectors:
            with gzip.open(P/'data/compare'/('input-'+r['group']+'.json.gz')) as stream:
                genesis=json.loads(base64.b64decode(json.load(stream)['Genesis']))
            vectors[r['group']]=[e['address'] for e in genesis['validators']]
        v=vectors[r['group']]
        match=[sorted(v).index(v[int(a)])for a in r['authors'].split()]
        require(order==match,('recorded authors',r['index'],r['first']))
        exact=(u[0]==u[1]==u[2] and u[3]==3*u[0])
        if exact:require(order==example,'exact split turns')
        by_curve.append(dict(group=int(r['group']),period_start=int(r['first']),prior=u,exact=exact,weights=w,counts=[order.count(i)for i in range(4)]))
    require({(x['group'],x['period_start']) for x in by_curve if x['exact']}=={(2,61),(3,21)},'exact mix')
    require(len({(x['group'],x['period_start']) for x in by_curve})==12,'unique completed periods')
    require([sum(x['counts'][i] for x in by_curve) for i in range(4)]==[54,48,49,89],'rank totals')
    p99=lambda x:round(1000*float(x['lag_ms_99']))
    delays={(int(x['group']),x['arm']):p99(x)for x in runs}
    group=range(1,5)
    medians={};comparison={}
    for name in ('stock','app','rr','history','recent','work'):
        medians[name]=statistics.median(delays[g,name]for g in group)/1000
        if name=='stock':continue
        tostock=[delays[g,name]-delays[g,'stock']for g in group]
        against=[delays[g,'work']-delays[g,name]for g in group]
        comparison[name]=dict(above_stock_us=tostock,work_minus_policy_us=against)
        if name in ('rr','history','recent'):
            require(min(tostock)>0 and min(against)<0<max(against),'pair directions')
    records=[x for x in table('attempts')if x['suite']=='curve'and x['rate']=='768'and x['group']=='2']
    by_arm={z['arm']:p99(z) for z in records}
    change=by_arm['work768']-by_arm['stock768']
    slopes=[x for x in table('attempts')if x['suite']=='steady'and x['rate']=='512' and x['group']=='1']
    require(len(slopes)==1,'512/s drift')
    drift=round(float(slopes[0]['last24'])*1000)-round(float(slopes[0]['first24'])*1000)
    require(change==391305 and drift==56322,'round once after differences')
    n,k,l,b=7,2,3,1
    bounds=[]
    for c in (2,3):
        coeff=Fraction(k*b+c,(k+l)*b+c)
        offset=Fraction(l*(n*k*b+(n-l)*c),n*((k+l)*b+c))
        cost=Fraction(k*b+c,(n-k)*b)
        add=k*(1+Fraction(c,n*b))
        bounds.append(dict(c=c,eta=str(coeff),C=str(offset),block_ceiling_20=int(coeff*20+offset),silent_slope=str(cost),silent_offset=str(add),failed_ceiling_20=int(min(40,cost*20+add))))
    require(bounds[1]['eta']=='5/8' and bounds[1]['C']=='39/28' and bounds[1]['block_ceiling_20']==13,'three other successful proposers')
    require([z['failed_ceiling_20']for z in bounds]==[18,22],'five other successful proposers')
    return dict(by_address=by_curve,bounds=bounds,median_p99_ms=medians,paired=comparison,change_768_us=change,drift_512_us=drift)
def format_csv(rows):
    f=io.StringIO()
    w=csv.DictWriter(f,fieldnames=list(dict.fromkeys(k for r in rows for k in r)),lineterminator='\n')
    w.writeheader();w.writerows(rows)
    return f.getvalue()
def process():
    orig=P/'data/pressure';new=A/'data'
    opening=doc(orig/'plan.json');retest=doc(new/'plan.json')
    require(opening.pop('start')!=retest.pop('start') and opening==retest,'all timing settings and binary digests')
    spec=doc(P/'release.json')
    require(opening['binaries']==spec['expected']['windows-amd64'],'same frozen build')
    require(all(digest(P/'harness'/k)==d for k,d in opening['drivers'].items()),'frozen controller')
    require(digest(P/'pressure.py')==spec['analysis']['files']['pressure.py'],'frozen order')
    test=doc(A/'method.json')
    require(test['timing_source']==digest(P/'timing.go.txt'),'callback source')
    for k in ['input-1.json.gz','1-1-joint.json.gz']:require(test['fixture'][k]==digest(P/'data/local4'/k),'timing fixture')
    for phase in ('callbacks','pressure'):
        sample=test[phase]
        require(len(sample['cpu'])==60 and sample['idle_input_gate'] and sample['ac_power'],'pre-run conditions')
        require(statistics.mean(sample['cpu'])<=10 and sorted(sample['cpu'])[56]<=20,'CPU pre-check')
        require(round(statistics.mean(sample['cpu']),3)==sample['cpu_mean_pct'] and sorted(sample['cpu'])[56]==sample['cpu_p95_pct'],'reported pre-check')
    require(all(not t['adaptive_sync']and not t['state_sync'] for t in doc(A/'config.json')['templates']),'sync settings')
    require(len(doc(A/'config.json')['templates'])==8,'configuration templates')
    first,a=checkclock(P/'results/timing.json')
    second,b=checkclock(A/'timing.json')
    require(first==second,'callback repetition order, state and sizes')
    prior,c,key1=recount('initial',orig,P/'results/pressure.json')
    rep,d,key2=recount('repeat',new,A/'replay.json')
    require(key1.isdisjoint(key2),'fresh generated identities')
    result=dict(initial=c,repeat=d,callbacks=dict(initial=a,repeat=b),regional_recalculation=published_controls())
    return result,format_csv(prior+rep)
def check_readme(summary,encoded):
    # Check the visible comparison against counts, including even the slower repeat.
    guide=(A/'README.md').read_text('utf8')
    rows=list(csv.DictReader(io.StringIO(encoded)))
    require(len(rows)==48 and all(r['completed']=='1' for r in rows),'48 measured networks')
    def runs(session,policy,rate):
        a=[r for r in rows if r['session']==session and r['policy']==policy and int(r['rate'])==rate]
        require([int(r['group']) for r in a]==[1,2],'two groups')
        return a
    def pair(tag,policy,rate):
        def fmt(r):
            if r['by_2s']==r['planned']:return '100%'
            return "{:.2f}%".format(100*int(r['by_2s'])/int(r['planned']))
        return ', '.join(fmt(t) for t in runs(tag,policy,rate))
    for policy,rate in [('Work',512),('Validate',1024),('Work',1024),('Work',2048)]:
        name=f'{policy} at {rate:,}/s, read within two seconds'
        display=[name,pair('initial',policy,rate),pair('repeat',policy,rate)]
        require('| '+' | '.join(display)+' |' in guide,'README '+name)
    times=[next(z for z in summary['callbacks'][k]if z['n']==512)['process_ms'][1] for k in ('initial','repeat')]
    require('| 512 claims, ProcessProposal | %.2f ms | %.2f ms |'%tuple(times) in guide,'README callback')
    for session in ('initial','repeat'):
        require(all(r['by_2s']==r['planned']for r in runs(session,'Stock',2048)),'Stock deadlines')
        require(all(int(r['by_2s'])<int(r['planned'])for r in rows if r['session']==session and r['rate']=='4096'),'top offer')
def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--build',type=Path,help='Output of precision/rebuild.py')
    a=parser.parse_args()
    v,c=process()
    check_readme(v,c)
    require(v==doc(A/'summary.json') and c==(A/'observations.csv').read_text('utf8'),'reported results')
    for k in ['initial','repeat']:
        print(k,v[k]['verified'],v[k]['counts']['unseen'],'unseen',v['callbacks'][k][5]['process_ms'],'Process 512 (ms)')
    print('Recomputed local counts, callback medians and selected regional comparisons.')
    if a.build:
        b=a.build.resolve();tag='windows-amd64' if os.name=='nt'else 'linux-amd64'
        for folder,res in [(P/'data/pressure',P/'results/pressure.json'),(A/'data',A/'replay.json')]:
            subprocess.run([sys.executable,'-B',P/'verify.py',folder,b/tag,'--compare',res],check=True)
        subprocess.run([sys.executable,'-B',A/'check_config.py',b],check=True)
        print('Native and configuration checks passed.')
    else:print('For signature replay, rebuild with precision/rebuild.py and add --build.')
if __name__=='__main__':main()
