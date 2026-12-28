"""Independent, no-network recount for the additional high-load Work vs RR pairs.
Python 3.11+. The original cohort and the later paired comparison are disjoint.
For native block and vote verification use replay_rr.py as documented.
"""
from pathlib import Path
from collections import Counter, defaultdict
from statistics import median
from fractions import Fraction
from datetime import datetime
from itertools import product
from hashlib import sha256
import argparse, base64, csv, gzip, io, json, math, sys

HERE = Path(__file__).resolve().parent
BATCHES = ('rrfirst','rrsecond')
RATES = (768,1024)
WINDOW = 32_000_000
LOADS = ('rr','work')

def need(b,what):
    if not b:
        raise ValueError(what)

def load(p,expected=None):
    raw=p.read_bytes()
    if expected:
        need(sha256(raw).hexdigest()==expected, 'hash '+p.name)
    if p.suffix=='.gz':
        raw=gzip.decompress(raw)
    return json.loads(raw)

def records(p):
    return list(map(json.loads,p.read_bytes().splitlines()))

def decode(blob):
    return base64.b64decode(blob,validate=True)

def q_ms(xs,p=99):
    need(len(xs)>0,'latency observations')
    return sorted(xs)[(p*len(xs)-1)//100]/1000

def fixture(f):
    a=load(f)
    g=json.loads(decode(a['Genesis']))
    ids=[v['address'] for v in g['validators']]
    need(len(set(ids))==len(ids)==4 and ids[0]==max(ids),'four addresses and designated beneficiary')
    need(all(int(v['power'])==1 for v in g['validators']),'vote weights')
    need(a['subjects']==[ids[0]]*3+ids[1:],'mixed workload')
    return a,ids

def count(x,ref,claims,ids):
    c=x['cell']; rate=c['rate']; n=rate*32; mode=c['mode']
    need(c['n']==4 and c['profile']=='mixed' and mode in LOADS and c['case']=='clean' and
         not c['trace'] and not c['verbose'] and c['arm']=='T' and c['seconds']==32 and
         c['period']==20 and c['budget']==3,'treatment')
    meta=x['meta']
    need(meta['plan']==[[]]*4 and not meta['cuts'] and
         [a['action'] for a in meta['actions']]==['sender-launch','sender-done'],'no fault')
    rules=meta['rules']
    need(rules['Mode']==mode and rules['Period']==20 and rules['Budget']==3,'deployed policy')
    need(x['Lanes']==32 and x['DrainSeconds']==25,'sender settings')
    req=x['Response']
    need(len(req)==n and len(claims['Inputs'])>=n,'scheduled inputs')
    dig=sha256()
    for raw in claims['Inputs'][:n]:
        dig.update(decode(raw))
    need(dig.hexdigest()==x['Digest'],'signed prefix digest')
    times={}; last=-1; included=[]
    for i,z in enumerate(x['Blocks'],1):
        t=z['Us']
        need(z['Height']==i and (x['First']<i<=x['LastSeen'])==(t>=0),'heights and read order')
        need(z['Author']==z['Wire']['header']['proposer_address'] and z['Author'] in ids,'creator')
        if t<0:
            continue
        need(last<=t<=57_000_000,'ingress timestamp')
        last=t
        if t<=WINDOW:
            included.append(z)
        for k in z['Users']:
            need(k not in times and 0<=k<n and 0<=req[k][0]<=t and req[k][2] in (0,-1),'one read per sent request')
            times[k]=t
    need(included,'in-window blocks')
    sent=sum(a>=0 for a,_,_ in req)
    for k,(t,ack,code) in enumerate(req):
        need((code==-3 and t==ack==-1) or
             (code!=-3 and k*1_000_000//rate<=t<WINDOW and ack>=t),'dispatch')
    delay=[v-req[k][0] for k,v in times.items()]
    sched=[v-k*1_000_000//rate for k,v in times.items()]
    by32=sum(v<=WINDOW for v in times.values())
    by34=sum(v<=WINDOW+2_000_000 for v in times.values())
    deadline=sum(t<=2_000_000 for t in sched)
    acked=sum(c==0 for _,_,c in req)
    missing=sum(c==0 and i not in times for i,(_,_,c) in enumerate(req))
    fav=[b for b in included if b['Author']==ids[0]]
    settled=[b for b in included if b['Height']>20]
    full=defaultdict(list)
    for b in settled:
        full[(b['Height']-1)//20].append(b)
    complete=[v for _,v in full.items() if len(v)==20]
    need(sum(len(b['Users']) for b in included)==by32,'window assignment')
    need(ref['planned']==n and ref['sent']==sent and ref['seen_in']==by32 and
         ref['positive']==acked and ref['acknowledged_unseen']==missing and
         ref['observed']==len(times) and ref['by_2s']==deadline and ref['read_plus_2s']==by34 and
         ref['lag_ms_99']==q_ms(delay) and ref['scheduled_ms_99']==q_ms(sched) and
         ref['blocks']==len(included) and ref['settled']==len(settled) and
         ref['postperiod_authors'][0]==sum(b['Author']==ids[0] for b in settled) and
         ref['nonzero']==sum(b['Round']>0 for b in included),'receipt and independent recount')
    # Check the two ways of computing one creator's blocks per second.
    need(Fraction(len(fav),len(included))*Fraction(len(included),32)==Fraction(len(fav),32),'rate identity')
    return dict(planned=n,sent=sent,unsent=n-sent,ack=acked,ack_unseen=missing,
                observed=len(times),unseen=n-len(times),deadline=deadline,miss=n-deadline,
                deadline_pct=round(100*deadline/n,6),reads=by32,read_rate=by32/32,
                reads_by_34=by34,p50_ms=q_ms(delay,50),p99_ms=q_ms(delay),
                scheduled_p99_ms=q_ms(sched),dispatch_lag_p99_ms=q_ms([a-i*1_000_000//rate for i,(a,b,c) in enumerate(req) if a>=0]),
                total=len(included),total_per_s=len(included)/32,created=len(fav),
                created_per_s=len(fav)/32,share_pct=round(100*len(fav)/len(included),6),
                created_with_users=sum(bool(b['Users']) for b in fav),
                median_bytes=median(b['Bytes'] for b in included),users_per_block=round(by32/len(included),6),
                nonzero=ref['nonzero'],settled=len(settled),unequal=ref['unequal'],
                complete_periods=len(complete),created_full=sum(b['Author']==ids[0] for period in complete for b in period))

def stats(nums):
    need(nums,'empty vector')
    return {'median':round(median(nums),6),'min':min(nums),'max':max(nums),
            'positive':sum(t>0 for t in nums),'tie':nums.count(0),'negative':sum(t<0 for t in nums)}

def pool(vals):
    sums={key:sum(a[key] for a in vals) for key in (
        'planned','sent','unsent','ack','ack_unseen','observed','unseen','deadline','miss','reads',
        'reads_by_34','total','created','created_with_users','nonzero','settled','unequal','complete_periods','created_full')}
    t=32*len(vals)
    sums.update(seconds=t,created_per_s=sums['created']/t,total_per_s=sums['total']/t,read_rate=sums['reads']/t,
                share_pct=round(100*sums['created']/sums['total'],6),
                deadline_pct=round(100*sums['deadline']/sums['planned'],6))
    return dict(pooled=sums,per_run={k:stats([a[k] for a in vals]) for k in
              ['total','created','read_rate','p50_ms','p99_ms','scheduled_p99_ms','median_bytes','users_per_block',
               'dispatch_lag_p99_ms','created_per_s','share_pct','created_with_users','deadline_pct']})

def contrasts(entries):
    pairs=[]
    for group in sorted(set(r['group'] for r in entries)):
        n=[r for r in entries if r['group']==group]
        need(len(n)==2 and {r['mode'] for r in n}==set(LOADS) and abs(n[0]['index']-n[1]['index'])==1,'adjacent pair')
        if any(r['status']!='ok' for r in n):
            continue
        a,b=sorted(n,key=lambda r:r['mode']=='rr')
        need(a['input']==b['input'] and a['rate']==b['rate'],'paired prefix')
        d={k:round(a[k]-b[k],6) for k in ('reads','read_rate','reads_by_34','p50_ms','p99_ms','scheduled_p99_ms',
           'total','created','created_per_s','share_pct','created_with_users','miss','deadline_pct','median_bytes')}
        pairs.append(dict(rate=a['rate'],group=group,first=n[0]['mode'],**d))
    valid={p['group'] for p in pairs}
    if not pairs:
        return pairs,dict(complete=0)
    output={m:pool([r for r in entries if r['group'] in valid and r['mode']==m]) for m in LOADS}
    output['complete']=len(pairs)
    output['work_minus_rr']={k:stats([p[k] for p in pairs]) for k in list(pairs[0])[3:]}
    output['by_first_policy']={m:{k:stats([p[k] for p in pairs if p['first']==m]) for k in
          ['p99_ms','read_rate','total','created']} for m in LOADS if any(p['first']==m for p in pairs)}
    r,w=[output[m]['pooled'] for m in LOADS]
    output['relative_creator_gain_pct']=round(100*(w['created']-r['created'])/r['created'],6) if r['created'] else None
    return pairs,output


def analyze(root,labels=BATCHES):
    protocol=load(root/'protocol.json')
    need(sha256((root/'matched_rr.py').read_bytes()).hexdigest()==protocol['design_sha256'],'frozen order script')
    original=load(root.parent/'release.json')
    need(protocol['release']==original['deployment'],'original deployment')
    data=[]; fixtures=set(); ids_seen=set(); plans=[]; native=Counter()
    previous=None
    for label in labels:
        wd=root/'data'/label; plan=load(wd/'plan.json'); info=load(wd/'verified.json')
        need(plan['start']>protocol['utc'] and plan['plan']==protocol['order'][label] and
             plan['suite']==info['suite']==label and plan['mode']==info['mode']=='five-host-ssh','protocol')
        expected={k[4:]:v for k,v in original['components'].items() if k.startswith('bin/') and not k.endswith('.json')}
        need(plan['binaries']==dict(files=expected,platform='linux-amd64') and
             plan['drivers']=={k:h for k,h in original['components'].items() if k.endswith('.py')},'matched binaries')
        report=load(root/'results'/(label+'.json'))
        need(report['campaign']==label and report['kind']==plan['mode'],'receipt')
        a=records(wd/'started.ndjson'); b=records(wd/'runs.ndjson')
        need(len(a)==len(b)==info['cells']==16 and info['captured']==sum(x['status']=='ok' for x in b)
             and info['failed']==16-info['captured'],'denominator')
        native.update(report['native'])
        prev_group=0
        for i,(start,rec,entry) in enumerate(zip(a,b,report['attempts'],strict=True),1):
            g=(i-1)//4+1; cfg=plan['plan'][g-1][(i-1)%4]; rep=cfg['rep']
            need(start=={k:rec[k] for k in start} and rec['index']==entry['index']==i and
                 rec['group']==entry['group']==g and rec['cell']==entry['cell']==cfg and
                 entry['run']==rec['file']==f"{g}-{1+(i-1)%4}-{cfg['mode']}{cfg['rate']}.json.gz" and
                 rep==g+4*BATCHES.index(label),'cell')
            need(datetime.fromisoformat(rec['finished'])>=datetime.fromisoformat(rec['began']) and
                 (previous is None or datetime.fromisoformat(rec['began'])>=previous),'sequential trials')
            previous=datetime.fromisoformat(rec['finished'])
            if g!=prev_group:
                prev_group=g
                order=plan['plan'][g-1]
                need(len(order)==4 and set((s['rate'],s['mode'])for s in order)==set(product(RATES,LOADS)),'four conditions')
                plans.append((int(order[0]['rate']==1024),)+tuple(
                     int(next(s for s in order if s['rate']==r)['mode']=='rr') for r in RATES))
                inp=wd/f'input-{g}.json.gz'
                digest=sha256(inp.read_bytes()).hexdigest()
                a0,ids=fixture(inp)
                need(a0['rep']==rep and len(a0['Inputs'])==32768 and digest not in fixtures and
                     not ids_seen.intersection(ids),'fresh groups')
                fixtures.add(digest);ids_seen.update(ids)
            need(digest==rec['fixture'] and entry['completed']==(rec['status']=='ok'),'fixture or status')
            row=dict(group=rep,batch=label,index=i,rate=cfg['rate'],mode=cfg['mode'],status=rec['status'])
            if rec['status']=='ok':
                datafile=load(wd/rec['file'],rec['sha256'])
                need(datafile['cell']==cfg,'record condition')
                row['input']=datafile['Digest']
                row.update(count(datafile,entry['metrics'],a0,ids))
            else:
                need(rec['status']=='failed','unknown attempt')
            data.append(row)
    if labels==BATCHES:
        need(len(fixtures)==8 and set(plans)==set(product((0,1),repeat=3)),'all orders')
    need(native['runs']==sum(x['status']=='ok' for x in data),'receipt coverage')
    summary={'attempted':len(data),'native':dict(native),'by_rate':{}}
    differences=[]
    for rate in RATES:
        trial=[r for r in data if r['rate']==rate]
        d,out=contrasts(trial)
        differences.extend(d)
        summary['by_rate'][str(rate)]=out
    return data,differences,summary

def csvout(rows):
    cols=list(dict.fromkeys(f for row in rows for f in row))
    output=io.StringIO()
    writer=csv.DictWriter(output,fieldnames=cols,lineterminator='\n')
    writer.writeheader()
    writer.writerows(rows)
    return output.getvalue().encode()

def format_summary(summary):
    print('Separate regional RR comparison:',summary['attempted'],'networks,',summary['native'])
    for rate,v in summary['by_rate'].items():
        n=v['complete']
        if not n:
            print('No complete pairs at',rate)
            continue
        print(rate,'requests/s,',n,'pairs')
        for m in LOADS:
            p=v[m]['pooled']
            print(m, 'creator/total',str(p['created'])+'/'+str(p['total']),
                  'over',p['seconds'],'s, rate',round(p['created_per_s'],5),
                  'p99 median (ms)',v[m]['per_run']['p99_ms']['median'],
                  'deadline',str(p['deadline'])+'/'+str(p['planned']))
        print('Relative pooled creator gain (%)',v['relative_creator_gain_pct'])
        for first,g in v['by_first_policy'].items():
            print('Work - RR median p99 (ms) when',first,'went first:',g['p99_ms']['median'])
        for k in ['read_rate','p99_ms','total','created','created_with_users']:
            print('Work - RR',k,v['work_minus_rr'][k])

def calibration(root):
    import importlib.util
    reference=load(root.parent/'hardware.json')
    actual=load(root/'hardware.json')
    need(actual['ntp_verified'] and actual['private_only'] and
         actual['links']==3 and actual['routes']==6 and
         set(reference['hosts'])==set(actual['hosts']),'network inventory')
    for role,host in actual['hosts'].items():
        need(all(host[k]==reference['hosts'][role][k] for k in
             ('RegionId','Cpu','Memory','InstanceType','diskGiB','privateOnly','performanceLevel','arch','Category')),
             'configuration '+role)
    src=root.parent/'echo_rtt.py'
    doc=load(root/'rtt.json')
    dig=load(root.parent/'release.json')['analysis']['files']['echo_rtt.py']
    need(sha256(src.read_bytes()).hexdigest()==dig and
         sha256(src.read_text(encoding='utf8').encode()).hexdigest()==doc['program'],'echo program')
    spec=importlib.util.spec_from_file_location('echo_rtt',src)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out=mod.summarize(doc)
    need(out==load(root/'directions.json') and len(out)==12 and
         all(d['n']==32 for d in out),'directional medians')
    print('Five host profiles and 384 echoes verified.')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,default=HERE)
    parser.add_argument('--write',action='store_true',help='create fresh summaries if absent')
    a=parser.parse_args()
    calibration(a.root.resolve())
    rows,changes,result=analyze(a.root.resolve())
    contents={'runs.csv':csvout(rows),'paired.csv':csvout(changes),
              'summary.json':(json.dumps(result,indent=2,allow_nan=False)+'\n').encode()}
    for name,raw in contents.items():
        path=a.root/name
        if a.write:
            with path.open('xb') as f:
                f.write(raw)
        need(path.read_bytes()==raw,'mismatch '+name)
    format_summary(result)
    print('All recorded comparisons reproduced. For native replay run replay_rr.py separately.')

if __name__=='__main__':
    main()
