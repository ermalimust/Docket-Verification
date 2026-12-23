"""Independent integer and CSV checks for the second review. Python 3.10+.
Run after the legacy table reduction. Node separately checks the signatures
and replays each new G journal. No historical signing keys are required.
"""
import csv, gzip, hashlib, itertools, json, math, statistics
from collections import Counter, defaultdict
from pathlib import Path

root=Path(__file__).resolve().parents[1]
d=root/'evidence'
def need(ok,what):
    if not ok:raise ValueError(str(what))
def rows(p):
    with p.open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def sha(b):return hashlib.sha256(b).hexdigest()

def step(z,a,order,banned=()):
    for i,w in enumerate(a):z[i]+=w
    i=max((i for i in order if i not in banned),key=z.__getitem__)
    z[i]-=sum(a)
    return i

def prefix_bound(z,K,b,c):
    n=len(z);k=len(K);zj=max(z[j] for j in range(n) if j not in K)
    return (sum(max(0,n*b+z[i]-zj) for i in K)+k*(k+1)*c//2)//(n*b)
def fixed_bound(z,K,a):
    W=sum(a)
    return min(sum(max(0,W+z[i]-z[j]) for i in K)//
               (W-sum(max(0,a[i]-a[j]) for i in K)) for j in range(len(z)) if j not in K)
def exact(z,a,order,i):
    W=sum(a)
    return max(0,min((W+z[i]-z[j]-int(order.index(j)<order.index(i)))//
                   (W-a[i]+a[j]) for j in order if j!=i))
def initial(seq,K):return sum(1 for _ in itertools.takewhile(lambda x:x in K,seq))
def longest(seq,K):return max((sum(1 for _ in g) for inside,g in itertools.groupby(seq,K.__contains__) if inside),default=0)

def checks_math():
    """Finite, exact validation in addition to the arguments in the supplement."""
    count=Counter()
    for n in range(2,8):
        order=tuple(range(n))
        for k in range(1,n):
            m=n-k
            for members in itertools.combinations(order,k):
                K=set(members)
                outsiders=[i for i in order if i not in K]
                for b,c in itertools.product([1,2,3],range(1,6)):
                    a=[b+c*(i in K) for i in order]
                    z=[0]*n;W=sum(a);P=W//math.gcd(b,c)
                    seq=[step(z,a,order) for _ in range(P)]
                    need(z==[0]*n,'period closure')
                    R=longest(seq*2,K)
                    def u(s):
                        q,r=divmod(s-1,m)
                        whole,rem=divmod(s*c+W*q,n*b)
                        return whole+int(rem>0 or min(K)<outsiders[r])
                    t=max(k*(u(s+1)-u(s)) for s in range(1,1+m*b//math.gcd(b,c)))
                    need(R==t and (R-2*k)*2*n*b<k*(3*k+1)*c,'batch formula')
                    if b==1 and k*c%n:need(t==k*(2+c//n+k*c//n),'short formula')
                    count['two_level_profiles']+=1
    order=(0,1,2);ks=[set(k) for s in (1,2) for k in itertools.combinations(order,s)]
    for columns in itertools.product(list(itertools.combinations_with_replacement([1,2,3],5)),repeat=3):
        z=[0]*3;seq=[step(z,a,order) for a in zip(*columns)]
        for K in ks:
            R=longest(seq,K);k=len(K)
            need((R-2*k)*3<k*(3*k+1),'monotone run');count['monotone_checks']+=1
    # All weight paths of length 3 with entries in {1,2} at nine^2 initial leads.
    # Translation of all priorities by a common constant leaves the schedule unchanged.
    adaptive=list(itertools.product([1,2],repeat=3))
    for x,y in itertools.product(range(-4,5),repeat=2):
        z0=[x,y,0]
        bounds=[prefix_bound(z0,K,1,1) for K in ks]
        for path in itertools.product(adaptive,repeat=3):
            z=z0[:];seq=[step(z,a,order) for a in path]
            for K,B in zip(ks,bounds):
                need(initial(seq,K)<=B,'varying-weight carried prefix');count['varying_checks']+=1
        for a in itertools.product([1,2,3],repeat=3):
            for permutation in itertools.permutations(order):
                z=z0[:];seq=[step(z,a,permutation) for _ in range(12)]
                for K in ks:
                    R=initial(seq,K)
                    need(R<12 and R<=fixed_bound(z0,K,a),'fixed carried bound')
                    if len(K)==1:need(exact(z0,a,permutation,min(K))==R,'exact single')
                    count['fixed_checks']+=1
    for n in range(2,15):
        for k in range(1,n):
            K=set(range(k))
            for b,order,r in itertools.product([1,2,5],[tuple(range(n)),tuple(reversed(range(n)))],[0,1,2,3,4,7,8,12,19]):
                a=[b*(1+(i in K)) for i in range(n)]
                z=[0]*n
                for _ in range(r):
                    X=set()
                    for t in range(n):X.add(step(z,a,order,X))
                    need(len(X)==n,'cycle')
                need(z==[(n*(i in K)-k)*r*b for i in range(n)],'drift')
                R=k*(r+1)
                need(R<=prefix_bound(z,K,b,b) and R<=fixed_bound(z,K,a),'carried bound')
                need(initial([step(z,a,order) for _ in range(R+1)],K)==R,'recovery prefix')
                count['cycle_constructions']+=1
    for m in range(1,9):
        for h in range(1,m+1):
            k=m-h;order=tuple(reversed(range(m)))
            a=[2]*k+[1]*h;z=[0]*m
            for t in range(k):need(step(z,a,order)<k,'high setup')
            X=set()
            for t in range(h):
                i=step(z,a,order,X);need(i>=k,'responsive setup');X.add(i)
            for t in range(2*k+1):
                if len(X)==m:X.clear()
                i=step(z,a,order,X)
                need((i>=k)==(t==2*k),'Theorem 9')
                X.add(i)
            count['selection_tightness']+=1
    return dict(count)

def carry():
    base=d/'carry';plan=json.loads((base/'plan.json').read_bytes())
    for name,digest in plan['source'].items():
        p=(root/'code'/name).resolve()
        need(p.is_relative_to(root/'code') and sha(p.read_bytes())==digest,'program '+name)
    need(plan['pilot'] is False and plan['heights']==15 and plan['timeout_ms']==800,'campaign')
    ix=[json.loads(r) for r in (base/'runs.ndjson').read_bytes().splitlines()]
    jobs=[job for group in plan['sets'] for job in group]
    cycles=(0,1,2,4,8);expected=set(itertools.product((1,2,3),cycles,(0,1)))
    need(len(ix)==len(jobs)==len(expected)==len(list(base.glob('*.gz'))),'file count')
    genesis={};omissions=0;seen={};rejected=Counter();votes=0
    names=['v1','v2','v3','v4']
    for row,job in zip(ix,jobs):
        p,r,e=job['rep'],job['cycles'],job['extra']
        expected.remove((p,r,e))
        file='r%d_%d_%d.ndjson.gz'%(p,r,e)
        buf=(base/file).read_bytes()
        need(dict(**job,file=file,sha256=sha(buf))==row,'manifest '+file)
        v=json.loads(gzip.decompress(buf));g=v['genesis'];gamma=g['gamma']
        need(v['job']==job and v['H']==15 and v['timeout']==800 and gamma['epoch']=='1','job')
        need([x['identity_id'] for x in gamma['validators']]==names and int(gamma['q'])==3 and int(gamma['f'])==1,'membership')
        need(all(g['omega']['parameters'][n]=='1' for n in ('baseline_weight','weight_cap','g_max')),'parameter')
        need(genesis.setdefault(p,g)==g,'genesis changed inside a group')
        tie=b'ACCUCHAIN+|RC7|TIE|'+bytes.fromhex(gamma['configuration_root'])
        order=tuple(sorted(range(4),key=lambda i:sha(tie+names[i].encode())))
        obs=v['observations'];records=v['records']
        need(len(obs)==15 and [t['name'] for t in records]==names,'coverage')
        need(len(set(o['auth'] for o in obs)|{v['auth']})==1,'authorization')
        cs=records[0]['commits']
        for t in records:
            need(t['commits']==cs and t['qc_events']==4*r and len(t['journal'])==16,'observations')
            rejected.update(t['rejections'])
        z=[0]*4;a=[1]*4;seq=[];silence=[]
        for h,o in enumerate(obs,1):
            fail=4*r if h==5 else 0;X=set();steps=[]
            for rank in range(fail+1):
                if len(X)==4:X.clear()
                if h==5 and rank==fail:
                    need(z==[3*r*e,-r*e,-r*e,-r*e],'priority before success')
                    if e:need(exact(z,a,order,0)==r+1 and prefix_bound(z,{0},1,1)==r+1,'exact recovery run')
                i=step(z,a,order,X);steps.append(names[i])
                if rank<fail:X.add(i);silence.append([rank,names[i]])
            if h==4:a[0]+=e
            need(o==dict(h=h,first=steps[0],root=cs[h-1]['root'],auth=v['auth'],priorities=z,weights=a),'integer trace')
            seq.append(steps[-1])
            for t in records:
                q=t['journal'][h];pr=q['proposal'];u=pr['body']
                need(cs[h-1]==dict(h=h,round=fail,author=steps[-1],root=q['state_root'],digest=pr['digest']),'reported commit')
                need(int(u['height'])==h and int(u['round'])==fail and u['proposer']==steps[-1],'signed proposal')
                need(len(q['votes'])==len({x['signer_id'] for x in q['votes']})==3,'quorum')
                votes+=len(q['votes'])
                need(len(u['work_admissions'])==e*(h==4),'admission count')
                for work in u['work_admissions']:need(work['subject_validator']=='v1' and work['amount']=='1','credit')
                need(len(u['timeout_qcs'])==fail,'certificates')
                for idx,item in enumerate(u['timeout_qcs']):
                    b=item['body']
                    need(b['version']=='accuchain-rc7-timeout-v2' and int(b['round'])==idx and
                         (int(b['cycle']),int(b['cycle_position']))==divmod(idx,4) and
                         b['selected_proposer']==steps[idx],'timeout body')
        need(v['silences']==silence and len(silence)==4*r,'silence')
        omissions+=4*r
        tail=seq[4:]
        if e:need(initial(tail,{'v1'})==r+1 and tail[r+1]!='v1','prefix length')
        else:need(longest(tail,{tail[0]})==1,'control')
        seen[p,r,e]=tail
    need(not expected and omissions==360 and len({v['state_root'] for v in genesis.values()})==3,'coverage')
    for p,r in itertools.product((1,2,3),cycles):
        need(seen[p,r,0]==seen[p,0,0],'control sequence')
    return dict(runs=len(ix),heights=len(ix)*15,replica_commits=len(ix)*60,commit_votes=votes,
                omissions=omissions,cycles=cycles,weighted_prefix=[initial(seen[1,r,1],{'v1'}) for r in cycles],
                control_first_author_prefix=[initial(seen[1,r,0],{seen[1,r,0][0]}) for r in cycles],request_rejections=dict(rejected))

def schedule():
    def replay(b,c,order,failures):
        out=[];z=[0]*4;earned=[0]*4
        for h in range(1,97):
            a=[b+min(c,x) for x in earned];first=step(z,a,order)
            fail=int(failures and h%5==0 and first==0)
            winner=step(z,a,order,{first}) if fail else first
            out.append((h,'v%d'%(first+1),'v%d'%(winner+1),fail))
            earned[int(h>48)]+=1
        return out
    result={}
    for arm,b,c in [('docket',1,64),('lowcap',2,3)]:
        for scene in ('uniform','asymmetric'):
            patterns=[replay(b,c,order,scene=='asymmetric') for order in itertools.permutations(range(4))]
            if scene=='asymmetric':
                result[arm]=dict(sorted(Counter(sum(x[-1] for x in seq) for seq in patterns).items()))
            for rep in (1,2,3):
                def schedule_rows(name):
                    tab=rows(d/'schedule'/('%s_%s_%d.csv'%(scene,name,rep)))
                    return [(int(r['h']),r['first'],r['author'],int(r['round'])) for r in tab]
                live=schedule_rows(arm)
                need(live in patterns,'live sequence disagrees with all tie orders')
                if arm=='docket':need(live==schedule_rows('oracle'),'oracle sequence')
    need(result==dict(docket={14:12,15:12},lowcap={10:2,11:10,12:12}),'order sensitivity')
    return result

def queue():
    result={}
    for group,run_count,total in [('clients',60,62800),('extended',16,76800),('triples',36,172800)]:
        n=0;partial=0;nonempty=0
        files=sorted((d/group).glob('*_shots.csv'))
        for s in files:
            blocks=rows(s.with_name(s.name.replace('_shots','_prefix')))
            byheight={b['height']:b for b in blocks}
            need(len(byheight)==len(blocks),'prefix')
            for pos,t in enumerate(blocks):
                nonempty+=int(t['items']!='0')
                if t['replicas']!='7':
                    need(1<=int(t['replicas'])<7 and pos+1==len(blocks) and t['items']=='0','partial block')
                    partial+=1
            count=Counter()
            for r in rows(s):
                b=byheight[r['height']]
                need('v'+r['recipient']==b['author'] and r['status']=='ok' and r['observed_ms'],'recipient')
                count[b['height']]+=1;n+=1
            need(all(count[b['height']]==int(b['items']) for b in blocks),'join')
        need(n==total and len(files)==run_count,'client size')
        result[group]=dict(runs=len(files),observations=n,nonempty=nonempty,partial_terminal_empty=partial)
    need(sum(x["nonempty"] for x in result.values())==38659 and sum(x["partial_terminal_empty"] for x in result.values())==22,"tails")
    return result

def comparison():
    report={}
    for arm in ['P','A','D']:
        t=Counter();tail=[];rate_tally=Counter()
        for rep,rate in itertools.product([1,2,3],[0,8,32,64]):
            name='%d_%s_%d_'%(rep,arm,rate)
            blocks=rows(d/'comet'/(name+'blocks.csv'))
            tx=rows(d/'comet'/(name+'tx.csv')) if rate else []
            need(len(tx)==8*rate and all(r['code']=='0' and r['height'] and r['observed_ms'] for r in tx),'native follow-up')
            if rate:rate_tally[rate]+=sum(float(r['observed_ms'])>8000 for r in tx)
            if rate==64:tail.append(sorted(float(r['latency_ms']) for r in tx)[math.ceil(.99*len(tx))-1])
            if arm=='P':continue
            activated=defaultdict(list)
            for rec in tx:
                activated[rec['height']].append((0,0,0,1,2,3)[int(rec['index'])%6])
            credit=[0]*4
            for j,block in enumerate(blocks):
                if j:
                    prev=blocks[j-1]
                    need(int(block['h'])==int(prev['h'])+1,'gap')
                    if int(block['commit_round'])==0:
                        w=[1+min(64,x) for x in credit]
                        group='empty' if max(w)==1 else 'saturated' if min(w)==65 else 'unequal' if min(w)<max(w) else 'other'
                        t[group]+=1
                        t[group+'_hit']+=int(prev['predicted_next']==block['proposer'])
                        t['post_8s']+=int(float(block['t_ms'])>8000)
                for i in activated[block['h']]:credit[i]+=2
                need(sum(credit)==2*int(block['accepted_ids']),'credit')
            need(sum(credit)==2*len(tx),'coverage')
        if arm!='P':
            need([t[q] for q in ('empty','empty_hit','saturated','saturated_hit','unequal','unequal_hit','other','post_8s')]==
                 ([90,90,74,74,173,173,0,15] if arm=='D' else [90,0,64,16,171,50,0,14]),'native '+str(t))
        if arm=='D':need(rate_tally=={8:7,32:30,64:82},'censoring')
        report[arm]=dict(cache=dict(sorted(t.items())),late=dict(rate_tally),p99_64_ms=sorted(tail))
    return report

def historical():
    a=json.loads((d/'archive_scope.json').read_bytes())
    need(a['archive']=='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f','archive')
    need(len(set(t['run_id'] for t in a['native_recovery']))==len(a['native_recovery'])==5,'runs')
    for t in a['native_recovery']:
        need([t[k] for k in ('work_commit_height','recovery_height','recovery_round','full_restart_pre_height','full_restart_post_height')]==[3,4,1,4,6]
             and t['marker_app_hash']==t['event_app_hash'] and t['scheduled_round0_proposer']!=t['recovery_proposer']
             and len(t['assertions'])==9 and all(t['assertions'].values()),'native recovery')
    need([r['height'] for r in a['endurance_sample']]==[10,500,1000],'checkpoints')
    for t in a['endurance_sample']:
        need(t['binding_pass'] and t['marker_app_hash']==t['event_app_hash']==t['results_app_hash']==t['next_header_app_hash'],'endurance')
    src=d/'tables/regional.csv'
    r={t['cell_id']:t for t in rows(src if src.exists() else d/'regional_input.csv')}
    hi=[];late={};totals=Counter();factor=2**20/10**6
    need(len(r)==len(a['legacy_network'])==18,'telemetry')
    for t in a['legacy_network']:
        v=r[t['cell_id']]
        need(v['target_rate']==t['target_rate'] and float(v['cpu_pct'])==float(t['validator_cpu_mean_pct'])
             and float(v['egress_pct'])==float(t['validator_egress_peak_cap_pct'])
             and math.isclose(float(t['validator_egress_peak_host_mbit_s'])*10,float(v['egress_pct']))
             and float(v['measured_span_seconds'])==float(t['measurement_seconds']),'telemetry labels')
        excess=max(0,int(v['launched'])-int(v['completed'])-32)
        if excess:late[v['target_rate']+'_'+v['replicate']]=excess
        if t['target_rate']=='400':
            hi.append(t)
            for k in ['slots','launched','completed']:totals[k]+=int(v[k])
    def med(k):return statistics.median([float(v[k]) for v in hi])
    need(late=={'200_2':1,'400_1':1,'400_3':2} and totals=={'slots':2870,'launched':99,'completed':0},'tracers')
    return dict(no_poll_minimum=late,at400=dict(totals),host_cpu=round(med('validator_cpu_mean_pct'),1),
                process_cpu=round(med('validator_process_cpu_mean_pct'),1),loadgen_cpu=round(med('loadgen_cpu_mean_pct'),1),
                mbit_per_s=round(factor*med('validator_egress_mean_host_mbit_s'),2),
                peak_pct=round(factor*med('validator_egress_peak_cap_pct'),1))

def rotation():
    a=json.loads((d/'matrix/plan.json').read_bytes())['cases']
    by=Counter(('long' if v['campaign'] in ('curve','tail','deeptail') else 'short')+'_'+v['arms'].split(',')[0] for v in a)
    need(by==dict(short_old=184,short_new=184,long_old=64,long_new=32),'rotation')
    return dict(by)

def all_slots():
    """Each segment begins fully eligible; its final step can commit or
    finish a failed cycle. Test every prefix with exact integer arithmetic.
    """
    n=3;b=1;c=2
    order=tuple(range(n));sets=[set(s) for k in (1,2) for s in itertools.combinations(order,k)]
    templates=list(itertools.combinations_with_replacement((1,2,3),3))
    traces=checks=0
    for columns in itertools.product(templates,repeat=3):
        groups=tuple(zip(*columns))
        for lengths in itertools.product((1,2,3),repeat=3):
            traces+=1
            z=[0]*n;debit=[0]*n;wins=[0]*n;elapsed=weight=0
            pair=[[0]*n for _ in order]
            den,num=1,1;last=None
            for a,length in zip(groups,lengths):
                W=sum(a);X=set()
                if last is not None and W!=last:
                    den,num=den*W,num*W+den*(W-last)
                last=W
                for _ in range(length):
                    i=step(z,a,order,X);X.add(i);elapsed+=1;weight+=W
                    debit[i]+=W;wins[i]+=1
                    for p in order:
                        for q in order:
                            pair[p][q]+=max(0,a[p]-a[q])
                            need(debit[p]-debit[q]<=W+pair[p][q],'pair charging')
                    for K in sets:
                        k=len(K);s=k*(b+c);m=n*b+k*c
                        need(n*(m*sum(debit[x] for x in K)-s*weight)<=k*(n-k)*W*m,'weighted share')
                        need(n*den*(m*sum(wins[x] for x in K)-s*elapsed)<=k*(n-k)*num*m,'unweighted share')
                        checks+=1
    return dict(traces=traces,coalition_prefix_checks=checks)

def two_tier_carry():
    ncases=0
    for n in range(2,8):
        order=tuple(range(n))
        for k in range(1,n):
            for subset in itertools.combinations(order,k):
                K=set(subset)
                for b,c,r in itertools.product((1,2,3),(1,2,3,4,5,6),[0,1,2,4,8]):
                    a=[b+c*(i in K) for i in order]
                    z=[r*c*(n*(i in K)-k) for i in order]
                    whole,rem=divmod((n*r+1)*c,n*b)
                    length=k*(whole+int(rem>0 or 0 in K))
                    need(initial([step(z,a,order) for _ in range(length+1)],K)==length,'two-tier drift')
                    ncases+=1
    return ncases

def slots():
    base=d/'slots'
    plan=json.loads((base/'plan.json').read_bytes())
    for name,digest in plan['source'].items():
        p=(root/'code'/name).resolve()
        need(p.is_relative_to(root/'code') and sha(p.read_bytes())==digest,'program '+name)
    need(not plan['pilot'] and plan['heights']==24 and plan['timeout_ms']==800,'slot plan')
    jobs=[j for group in plan['sets'] for j in group]
    rows2=[json.loads(t) for t in (base/'runs.ndjson').read_bytes().splitlines()]
    need(len(jobs)==len(rows2)==len(list(base.glob('*.gz')))==8,'slots')
    need([j['silent'] for j in jobs]==[0,1,1,0,1,0,0,1],'balanced order')
    names=['v1','v2','v3','v4'];genesis={};summaries=[];by={};rejected=Counter()
    for job,row in zip(jobs,rows2):
        rep,silent=job['rep'],job['silent'];filename='r%d_%d.ndjson.gz'%(rep,silent)
        buf=(base/filename).read_bytes();v=json.loads(gzip.decompress(buf))
        need(dict(**job,file=filename,sha256=sha(buf))==row and v['job']==job,'slot index')
        g=v['genesis'];gamma=g['gamma']
        need(v['H']==24 and v['timeout']==800 and genesis.setdefault(rep,g)==g,'matched pair')
        need([x['identity_id'] for x in gamma['validators']]==names and int(gamma['f'])==1 and int(gamma['q'])==3,'membership')
        need(all(g['omega']['parameters'][n]=='1' for n in ('baseline_weight','weight_cap','g_max')),'params')
        tie=b'ACCUCHAIN+|RC7|TIE|'+bytes.fromhex(gamma['configuration_root'])
        order=tuple(sorted(range(4),key=lambda i:sha(tie+names[i].encode())))
        z=[0]*4;a=[1]*4;all_choices=[];authors=[];drops=[]
        records=v['records'];obs=v['observations']
        need(len(obs)==24 and [r['name'] for r in records]==names,'coverage')
        cs=records[0]['commits']
        for t in records:
            need(t['commits']==cs and len(cs)==24 and len(t['journal'])==25,'agreed')
            rejected.update(t['rejections'])
        for h,o in enumerate(obs,1):
            first=i=step(z,a,order);failed=int(h>=5 and silent and first==3)
            if h>=5:all_choices.append(first)
            if failed:
                drops.append([h,0,'v4']);i=step(z,a,order,{first})
                all_choices.append(i)
            if h>=5:authors.append(i)
            if h==4:
                need(z==[0]*4,'activation')
                a[0]+=1
            need(o==dict(h=h,first=names[first],root=cs[h-1]['root'],auth=v['auth'],priorities=z,weights=a),'slot replay')
            for t in records:
                q=t['journal'][h];pr=q['proposal'];u=pr['body']
                need(cs[h-1]==dict(h=h,round=failed,author=names[i],root=q['state_root'],digest=pr['digest']),'event')
                need(int(u['height'])==h and int(u['round'])==failed and u['proposer']==names[i],'block')
                need(len(q['votes'])==len({x['signer_id'] for x in q['votes']})==3,'votes')
                need(len(u['work_admissions'])==int(h==4),'claim count')
                for work in u['work_admissions']:need(work['amount']=='1' and work['subject_validator']=='v1','work')
                need(len(u['timeout_qcs'])==failed,'timeouts')
                for qc in u['timeout_qcs']:
                    b=qc['body']
                    need(b['version']=='accuchain-rc7-timeout-v2' and b['selected_proposer']=='v4'
                         and b['round']==b['cycle']==b['cycle_position']=='0','body')
        need(drops==v['silences'] and all(r['qc_events']==len(drops) for r in records),'omission')
        by[rep,silent]=[obs[3]['root'],all_choices]
        result=[all_choices.count(0),len(all_choices),authors.count(0),len(authors),len(drops)]
        need(result==([10,25,10,20,5] if silent else [8,20,8,20,0]),'opportunities and commits')
        summaries.append([rep,silent]+result)
    need(len({g['state_root'] for g in genesis.values()})==4,'replicate genesis')
    for rep in range(1,5):
        i,a=by[rep,0];j,b=by[rep,1]
        need(i==j and a==b[:20] and b==b[:5]*5,'matched trajectories')
    return dict(pairs=4,heights=192,charged_and_committed=summaries,request_rejections=dict(rejected))


def visibility():
    """Matched reach, signed contents, local pending queues and first inclusion."""
    base=d/'visibility'
    plan=json.loads((base/'plan.json').read_bytes())
    for name,digest in plan['source'].items():
        p=(root/'code'/name).resolve()
        need(p.is_relative_to(root/'code') and sha(p.read_bytes())==digest,'program '+name)
    need(not plan['pilot'] and plan['heights']=={'1':14,'64':140} and plan['timeout_ms']==800,'visibility plan')
    jobs=[j for group in plan['sets'] for j in group]
    ix=[json.loads(t) for t in (base/'runs.ndjson').read_bytes().splitlines()]
    scopes=('all','others','one');expected=set(itertools.product((1,2,3),(1,64),scopes))
    need(len(jobs)==len(ix)==len(list(base.glob('*.gz')))==18,'visibility trials')
    names=['v1','v2','v3','v4'];matched={};results={};rejected=Counter();count=0;receipts={};public={}
    for job,row in zip(jobs,ix):
        rep,cap,scope=job['rep'],job['cap'],job['scope']
        expected.remove((rep,cap,scope));H=4+2*(4+cap)
        filename='r%d_%d_%s.ndjson.gz'%(rep,cap,scope)
        buf=(base/filename).read_bytes();v=json.loads(gzip.decompress(buf))
        need(dict(**job,file=filename,sha256=sha(buf))==row and v['job']==job,'visibility manifest')
        g=v['genesis'];gamma=g['gamma']
        need(v['H']==H and v['timeout']==800 and public.setdefault(rep,gamma['validators'])==gamma['validators'],'keys')
        need([x['identity_id'] for x in gamma['validators']]==names and int(gamma['f'])==1 and int(gamma['q'])==3,'membership')
        params=g['omega']['parameters']
        need([int(params[k]) for k in ('baseline_weight','weight_cap','g_max')]==[1,cap,16],'configuration')
        tie=b'ACCUCHAIN+|RC7|TIE|'+bytes.fromhex(gamma['configuration_root'])
        order=tuple(sorted(range(4),key=lambda i:sha(tie+names[i].encode())))
        recs=v['records'];obs=v['observations']
        need(len(obs)==H and [r['name'] for r in recs]==names,'coverage')
        cs=recs[0]['commits']
        for t in recs:
            need(t['commits']==cs and len(cs)==H and len(t['journal'])==H+1 and t['qc_events']==0,'common observations')
            rejected.update(t['rejections'])
        z=[0]*4;a=[1]*4;history=[];authors=[];work=[];released=None;received=None;addr=[]
        for h,o in enumerate(obs,1):
            if len(history)==3 and released is None:
                released=h;addr=names if scope=='all' else names[1:] if scope=='others' else [history[-1]]
            before=[4]*4 if h==4 else [int(received is None and n in addr) for n in names]
            i=step(z,a,order);n=names[i];authors.append(n)
            if h>4 and i:history.append(n)
            if h==4:
                need(z==[0]*4,'initial priority');a[0]+=cap
            if h>4 and before[i]:received=h
            need(o==dict(h=h,first=n,root=cs[h-1]['root'],auth=v['auth'],before=before,
                         priorities=z,weights=a),'queue or scheduler trace')
            for t in recs:
                q=t['journal'][h];pr=q['proposal'];u=pr['body']
                need(cs[h-1]==dict(h=h,round=0,author=n,root=q['state_root'],digest=pr['digest']),'event')
                need(int(u['height'])==h and int(u['round'])==0 and u['proposer']==n and not u['timeout_qcs'],'proposal')
                need(len(q['votes'])==len({x['signer_id'] for x in q['votes']})==3,'votes')
                need(len(u['work_admissions'])==before[i],'all visible items included')
                for claim in u['work_admissions']:
                    need(claim['subject_validator']=='v1' and int(claim['amount'])==(16 if h==4 else 1),'work value')
                if t is recs[0]:work.extend(u['work_admissions'])
        count+=H
        need(len(work)==5 and len({x['work_id'] for x in work})==5 and receipts.setdefault(rep,work)==work,'identical signed input')
        need(len(history)==6 and len(set(history[:3]))==3,'two periods')
        need(released==v['firstOpen'] and addr==v['recipientNames'] and received==v['included'],'reported height')
        k=(rep,cap)
        vector=[g,authors,cs[released-2]['root'],cs[-1]['root']]
        need(matched.setdefault(k,vector)==vector,'common trajectory, predecessor and terminal state')
        results.setdefault(k,{})[scope]=received-released
    need(count==1386 and not expected and len({x[0]['public_key_pem'] for x in public.values()})==3,'coverage')
    answer={}
    for k,delay in sorted(results.items()):
        key='%d_%d'%k
        need(delay['all']==0 and delay['one']==3+k[1] and
             delay['others'] in ((2,) if k[1]==1 else (32,33)),'position of first eligible author')
        answer[key]=[delay[j] for j in scopes]
    return dict(delay_all_others_one=answer,heights=count,request_rejections=dict(rejected))

def success_checks():
    """Disjoint K,H. Use only integer arithmetic, including the pre-log correction.
    Every short group has a successful last choice. The second test also includes
    all-failure cycles with eligibility resets, and changes individual weights
    while preserving or increasing their sum after a successful choice.
    """
    def test(n,b,c,sk,ell,DK,DH,NK,NH,BK,BH,B,s,W,num,den):
        # D is cumulative weight paid at selected steps. N includes failed steps.
        Q=sk*(b+c)+ell*b
        bulk=sk*(b+c)
        edge=sk*ell*(n*b+(n-ell)*c)
        FH=NH-BH;FK=NK-BK
        need(n*DH>=ell*(n*b*s-(n-ell)*W),'outside debit floor')
        need(ell*DK-sk*DH<=sk*ell*(W+s*c),'cross debits')
        need(n*(Q*DK-bulk*(DK+DH))<=edge*W,'restricted weighted charge')
        need(n*den*(Q*NK-bulk*(NK+NH))<=edge*num,'restricted assignments')
        need(n*den*(Q*BK-bulk*(B+FH)+ell*b*FK)<=edge*num,'successful authors')
    n=3;b=1;c=2;ids=tuple(range(n))
    templates=list(itertools.combinations_with_replacement((1,2,3),3))
    pairs=[]
    for labels in itertools.product(range(3),repeat=n):
        K=[j for j in ids if labels[j]==1];H=[j for j in ids if labels[j]==2]
        if K and H:pairs.append((K,H))
    need(len(pairs)==12,'three-validator subsets')
    count=prefixes=0
    for cols in itertools.product(templates,repeat=n):
        for lengths in itertools.product((1,2,3),repeat=3):
            z=[0]*n;D=[0]*n;N=[0]*n;C=[0]*n;num=den=1;last=0;s=B=0
            for a,length in zip(zip(*cols),lengths):
                W=sum(a)
                if last and W>last: num,den=num*W+den*(W-last),den*W
                last=W;excluded=set()
                for t in range(length):
                    # Recompute directly instead of calling the production recurrence.
                    z=[x+y for x,y in zip(z,a)]
                    i=min(set(ids)-excluded,key=lambda j:(-z[j],j))
                    z[i]-=W;s+=1;N[i]+=1;D[i]+=W;excluded.add(i)
                    if t==length-1:C[i]+=1;B+=1
                    prefixes+=1
                    for K,H in pairs:
                        dk,dh=D[K[0]],D[H[0]];nk,nh=N[K[0]],N[H[0]];bk,bh=C[K[0]],C[H[0]]
                        if len(K)==2:dk+=D[K[1]];nk+=N[K[1]];bk+=C[K[1]]
                        if len(H)==2:dh+=D[H[1]];nh+=N[H[1]];bh+=C[H[1]]
                        test(n,b,c,len(K),len(H),dk,dh,nk,nh,bk,bh,B,s,W,num,den)
                        count+=1
    need((prefixes,count)==(162000,1944000),'short coverage')
    import random
    rand=random.Random(136017)
    cuts=cycles=dec=obs=zero=0
    for case in range(4000):
        n=rand.randrange(2,13);b=rand.randrange(1,8);c=rand.choice((1,2,5,9,64,200))
        k=rand.randrange(1,n);ell=rand.randrange(1,n-k+1)
        order=list(range(n));rand.shuffle(order)
        z=[0]*n;X=set();a=[rand.randrange(b,b+c+1) for _ in z]
        K=set(range(k));H=set(range(k,k+ell))
        num=den=1;W=sum(a);DK=DH=NK=NH=BK=BH=B=0
        for s in range(1,65):
            for j in order:z[j]+=a[j]
            i=max((v for v in order if v not in X),key=lambda v:z[v])
            z[i]-=W
            commit=(case%7!=0 and rand.randrange(10)<(1+case%9))
            B+=int(commit)
            if i in K:DK+=W;NK+=1;BK+=int(commit)
            if i in H:DH+=W;NH+=1;BH+=int(commit)
            test(n,b,c,k,ell,DK,DH,NK,NH,BK,BH,B,s,W,num,den)
            obs+=1;zero+=(B==0)
            if commit:
                X.clear()
                nxt=list(a)
                if rand.randrange(2):
                    rand.shuffle(nxt)
                j=rand.randrange(n);nxt[j]=rand.randrange(nxt[j],b+c+1)
                dec+=int(any(u<v for u,v in zip(nxt,a)))
                new=sum(nxt)
                if new>W:num,den=num*new+den*(new-W),den*new;cuts+=1
                W=new;a=nxt
            else:
                X.add(i)
                if len(X)==n:cycles+=1;X.clear()
    need(cycles>0 and dec>0 and cuts>0 and zero>0 and obs==256000,'extended paths')
    profiles=steps=withheld=0
    for n in range(2,10):
        for k in range(1,n):
            for ell in range(1,n-k+1):
                for b,c in itertools.product(range(1,4),range(1,7)):
                    for order in [tuple(range(n)),tuple(reversed(range(n)))]:
                        a=[b+c]*k+[b]*(n-k)
                        W=sum(a);z=[0]*n;zbase=[0]*n;X=set()
                        period=W//math.gcd(b,c)
                        hot=outside=0
                        profiles+=1
                        for t in range(2*period):
                            u=step(zbase,a,order)
                            i=step(z,a,order,X)
                            need(i==u and z==zbase,'exclusion changed schedule')
                            steps+=1
                            if i<k:hot+=1;X.clear()
                            elif i<k+ell:outside+=1;X.clear()
                            else:X.add(i);withheld+=1
                            if (t+1)%period==0:
                                need(not any(z) and hot>0 and outside>0,'profile period')
                                need(hot*ell*b==outside*k*(b+c),'success fraction tightness')
    need(profiles==4320,'profile count')
    return dict(disjoint_prefix_checks=count,short_prefixes=prefixes,stress_prefix_checks=obs,full_failure_cycles=cycles,
                no_success_yet=zero,weight_decreases=dec,total_increases=cuts,
                sharp_profiles=profiles,two_period_steps=steps,withheld=withheld)

def arbitrary_start():
    """Exact checks for the W_1 offset in S7.8 from nonzero initial z.
    Initial eligibility is full. Internal policy updates may redistribute
    weight while keeping its sum nondecreasing. All failures stay charged.
    """
    import random
    rng=random.Random(57994);checks=0;small_counter=None
    for case in range(3000):
        n=rng.randrange(2,11);ids=list(range(n));rng.shuffle(ids)
        k=rng.randrange(1,n);ell=rng.randrange(1,n-k+1)
        K=set(range(k));H=set(range(k,k+ell))
        b=rng.randint(1,5);c=rng.choice((1,2,3,7,11,64))
        orig=[rng.randint(-250,250) for _ in ids];z=orig.copy()
        a=[rng.randint(b,b+c) for _ in ids];W0=W=sum(a)
        score=lambda group:sum(max(orig[i]-orig[j],0) for i in group for j in H)
        P=n*b*score(K)+k*c*score(set(ids)-H)
        Q=k*(b+c)+ell*b;mu=k*(b+c)
        edge=k*ell*(n*b+(n-ell)*c)
        num=den=1;B=BK=FH=FK=0;X=set()
        for t in range(1,41):
            p=step(z,a,ids,X)
            passed=rng.randrange(4)>0
            if passed:
                B+=1;BK+=int(p in K);X.clear()
            else:
                FH+=int(p in H);FK+=int(p in K);X.add(p)
                if len(X)==n:X.clear()
            lhs=n*den*(Q*BK-mu*(B+FH)+ell*b*FK)
            need(W0*lhs<=W0*edge*num+den*P,'arbitrary start bound')
            if lhs>edge*num and small_counter is None:small_counter=[case,t]
            checks+=1
            if passed and rng.randrange(4)==0:
                rng.shuffle(a);j=rng.randrange(n);a[j]=min(a[j]+1,b+c)
                new=sum(a)
                if new>W:num,den=num*new+den*(new-W),den*new
                W=new
    need(small_counter is not None,'sensitivity to initial priorities')
    # Signed-run example in S7.4. One cycle leaves a lead of four.
    for order in itertools.permutations(range(4)):
        z=[0]*4;X=set();a=[2,1,1,1]
        for t in range(4):X.add(step(z,a,order,X))
        need(z==[3,-1,-1,-1],'one cycle priorities')
        P=sum(max(z[0]-z[j],0) for j in range(1,4))
        need(P==12 and step(z,a,order)==0 and step(z,a,order)==0 and step(z,a,order)!=0,'two wins')
        need(2*4*5>4*2*2+3*5 and 100*(4*P+P)==60*4*5*5,'offset of 3/5')
    return dict(paths=3000,prefixes=checks,without_offset_violation=small_counter,offset_example_tie_orders=24)

def seven_member():
    """Independent reconstruction from the seven local journals at each height.
    The prediction for the held-out member count uses no observed author totals.
    """
    base=d/'success'
    plan=json.loads((base/'plan.json').read_bytes())
    for name,digest in plan['source'].items():
        p=(root/'code'/name).resolve()
        need(p.is_relative_to(root/'code') and sha(p.read_bytes())==digest,'program '+name)
    need(not plan['pilot'] and all(plan[k]==v for k,v in dict(n=7,q=5,f=2,activation=7,periods=4,timeout_ms=800).items()),'seven plan')
    need(plan['sets']==[[dict(rep=i,silent=x) for x in order] for i,order in enumerate(itertools.permutations((0,1,2)),1)],'six orders')
    jobs=list(itertools.chain.from_iterable(plan['sets']))
    indices=[json.loads(t) for t in (base/'runs.ndjson').read_bytes().splitlines()]
    need(len(jobs)==len(indices)==len(list(base.glob('*.gz')))==18,'triple count')
    names=['v'+str(x) for x in range(1,8)];genesis={};rejected=Counter();pre={};traces={};by={}
    heights=0;timeouts=0;votes=0;qc_events=0;certs=0
    for job,row in zip(jobs,indices):
        rep,silent=job['rep'],job['silent'];fname='r%d_%d.ndjson.gz'%(rep,silent)
        buf=(base/fname).read_bytes();v=json.loads(gzip.decompress(buf))
        need(dict(**job,file=fname,sha256=sha(buf))==row and v['job']==job,'seven index')
        g=v['genesis'];gamma=g['gamma'];ell=5-silent
        end=7+4*(11-silent)
        need(v['H']==end and v['timeout']==800 and genesis.setdefault(rep,g)==g,'same genesis')
        need([x['identity_id'] for x in gamma['validators']]==names and int(gamma['f'])==2 and int(gamma['q'])==5,'seven membership')
        need(all(g['omega']['parameters'][t]==a for t,a in [('baseline_weight','1'),('weight_cap','2'),('g_max','2')]),'seven weights')
        tie=b'ACCUCHAIN+|RC7|TIE|'+bytes.fromhex(gamma['configuration_root'])
        order=tuple(sorted(range(7),key=lambda i:sha(tie+names[i].encode())))
        records=v['records'];obs=v['observations']
        need(len(obs)==end and [r['name'] for r in records]==names,'seven coverage')
        commits=records[0]['commits']
        for rec in records:
            need(rec['commits']==commits and len(commits)==end and len(rec['journal'])==end+1,'seven agreement')
            rejected.update(rec['rejections']);qc_events+=rec['qc_events']
        all_choices=[];authors=[];drops=[];z=[0]*7;a=[1]*7;plain=[0]*7
        for h,o in enumerate(obs,1):
            X=set();qids=[]
            while True:
                i=step(z,a,order,X)
                if h>=8:
                    # The lower tier rotates, so exclusion never changes the next winner here.
                    need(i==step(plain,a,order) and plain==z,'unrestricted trace')
                    all_choices.append(i)
                if not X:first=i
                if h<=7 or i<7-silent:break
                drops.append([h,len(X),names[i]]);qids.append(names[i]);X.add(i)
            if h>=8:
                authors.append(i)
                # beta=6/(6+ell), C=2*ell*(7+2*(7-ell))/(7*(6+ell)).
                # In this construction the chosen outside set and K never fail.
                need(7*((6+ell)*sum(j<2 for j in authors)-6*len(authors))<=2*ell*(7+2*(7-ell)),'seven service bound')
            if h==7:
                need(not any(z),'seven zero')
                a[0]=a[1]=3
                setup=[o['root'],records[0]['journal'][h]['proposal']['body']['work_admissions']]
                need(pre.setdefault(rep,setup)==setup,'shared activation')
            need(o==dict(h=h,first=names[first],root=commits[h-1]['root'],auth=v['auth'],priorities=z,weights=a),'seven replay')
            for rec in records:
                q=rec['journal'][h];pr=q['proposal'];u=pr['body']
                need(commits[h-1]==dict(h=h,round=len(X),author=names[i],root=q['state_root'],digest=pr['digest']),'seven commit')
                need(int(u['height'])==h and int(u['round'])==len(X) and u['proposer']==names[i],'seven block')
                need(len(q['votes'])==len({x['signer_id'] for x in q['votes']})==5,'seven votes')
                votes+=len(q['votes'])
                need(len(u['work_admissions'])==(2 if h==7 else 0),'seven claim count')
                if h==7:need(sorted((r['subject_validator'],r['amount']) for r in u['work_admissions'])==[('v1','2'),('v2','2')],'seven issued amounts')
                need([qc['body']['selected_proposer'] for qc in u['timeout_qcs']]==qids,'seven qcs')
                for ix,qc in enumerate(u['timeout_qcs']):
                    body=qc['body']
                    need(body['version']=='accuchain-rc7-timeout-v2' and int(body['round'])==ix and int(body['cycle'])==0 and int(body['cycle_position'])==ix,'seven qc order')
                    certs+=1
        need(v['silences']==drops and traces.setdefault(rep,all_choices)==all_choices,'seven omissions')
        need(all_choices==all_choices[:11]*4 and not any(z),'seven cycle')
        observed=[sum(x<2 for x in all_choices),len(all_choices),sum(x<2 for x in authors),len(authors),len(drops)]
        need(observed==[24,44,24,44-4*silent,4*silent] and by.setdefault(silent,observed)==observed,'seven result')
        need(observed[2]*(6+ell)==6*observed[3],'seven sharp ratio')
        heights+=end;timeouts+=len(drops)
    need(len({g['state_root'] for g in genesis.values()})==6 and len(pre)==6,'independent key sets')
    need((heights,timeouts,certs,votes)==(846,72,504,29610),'seven totals')
    return dict(runs=len(indices),counts_by_omissions=by,heights=heights,measured=heights-7*len(indices),replica_decisions=heights*7,
                assignments=44*len(indices),timeouts=timeouts,certificate_copies=certs,commit_votes=votes,
                qc_events=qc_events,request_rejections=dict(rejected))

def main():
    out={}
    for f in [seven_member,success_checks,arbitrary_start,visibility,slots,all_slots,two_tier_carry,carry,checks_math,queue,comparison,schedule,historical,rotation]:
        out[f.__name__]=f()
        print(f.__name__,out[f.__name__],flush=True)
    (d/'tables/reaudit.json').write_bytes((json.dumps(out,sort_keys=True,indent=2)+'\n').encode())
if __name__=='__main__':main()
