"""Repeat deterministic RC7 model checks in a fresh local tree and compare public outputs.
Reuse only the manifest-pinned test scripts and shared reference model. No old
validator config is required. Static four-validator schedules are independently
computed under all 24 permutations because the old public tie root is absent.
"""
from pathlib import Path
import collections,itertools,io,csv,json,math
import regress as r
def independent():
    base=r.rc+'allocation-study-01/'
    raw=list(csv.DictReader(io.StringIO(r.entry(base+'IDENTITY_SHARES.csv').decode('utf-8-sig'))))
    stats=list(csv.DictReader(io.StringIO(r.entry(base+'PROFILE_SUMMARY.csv').decode('utf-8-sig'))))
    compatible=[];byProfile=collections.Counter();traces={}
    measured=[int(e['proposer'][1:])-1 for e in r.commits(r.entry(r.rc+'network-longrun-01/run/v1/events.ndjson'))]
    r.must(len(measured)==10000,'long-run length')
    def choices(w,order,activate=False):
        z=[0]*4;N=sum(w);out=[]
        for t in range(10000):
            for j in range(4):z[j]+=1 if activate and t==0 else w[j]
            j=max(order,key=z.__getitem__)
            z[j]-=4 if activate and not t else N
            out.append(j)
        return out
    for order in itertools.permutations(range(4)):
        match=0
        for group in stats:
            label=group['profile']
            rec=[e for e in raw if e['profile']==label]
            r.must([e['identity_id'] for e in rec]==r.ids,'order')
            w=[int(e['scheduler_weight']) for e in rec]
            s=choices(w,order);counts=collections.Counter(s)
            longest=[0]*4
            for k,g in itertools.groupby(s):longest[k]=max(longest[k],len(list(g)))
            gaps=[];same=True;shares=[];errors=[]
            for j,e in enumerate(rec):
                positions=[0]+[t for t,p in enumerate(s,1) if p==j]+[10001]
                gap=max(y-x-1 for x,y in zip(positions,positions[1:]))
                gaps.append(gap)
                share=counts[j]/10000;shares.append(share)
                target=w[j]/sum(w);errors.append(abs(target-share))
                same &= (counts[j]==int(e['proposer_count']) and gap==int(e['maximum_missed_opportunities_between_selections'])
                        and longest[j]==int(e['longest_consecutive_selection_run'])
                        and math.isclose(target,float(e['target_share'])) and math.isclose(share,float(e['observed_share']))
                        and math.isclose(errors[-1],float(e['absolute_share_error']),abs_tol=1e-12))
            hhi=sum(s*s for s in shares)
            same &= (max(longest)==int(group['maximum_consecutive_run']) and max(gaps)==int(group['maximum_gap_any_validator'])
                    and math.isclose(hhi,float(group['observed_hhi'])) and math.isclose(1/(4*hhi),float(group['observed_jain_index']))
                    and math.isclose(sum(errors)/2,float(group['total_variation_distance']),abs_tol=1e-12))
            if same:match+=1;byProfile[label]+=1
        if match==4 and choices([9,1,1,1],order,True)==measured:
            compatible.append(['v'+str(j+1) for j in order])
    r.must(bool(compatible),'no common order')
    r.report('independent',profiles=len(stats),identity_rows=len(raw),tie_orders=24,profile_compatible_orders=byProfile,
        matching_static_profiles_and_activated_history=compatible,heights=len(measured))
def run(work):
    ex=r.extract(work)
    cases=[('tests/test_reference_model.mjs','reference-model-01'),('tests/test_security_mutations.mjs','security-mutation-01'),
           ('runners/run_finite_scheduler_model.mjs','finite-scheduler-01')]
    for name,key in cases:
        file=ex/name
        file.parent.mkdir(parents=True,exist_ok=True);file.write_bytes(r.entry(name))
        out=r.run(work,['experiments/'+name],180)
        reference=r.j(r.rc+key+'/RESULT.json')
        candidates=[json.loads(p.read_bytes()) for p in ex.rglob('RESULT.json') if p.parent.name==key]
        observed=json.loads(out)
        r.must(candidates and all(row==reference for row in candidates),key+' result does not match')
        r.must(observed['status']=='PASS','status')
        r.report(key,match=True,script_sha256=r.sha(file.read_bytes()),results={k:v for k,v in reference.items() if k not in ('cases','warning','scope_warning','domain')})
    name='runners/run_censorship_study.mjs'
    (ex/name).write_bytes(r.entry(name))
    for n,folder in [(4,'censorship-01-n4'),(7,'censorship-01')]:
        base=work/('test'+str(n))
        r.run(work,['experiments/'+name,'--n',str(n),'--horizon','20000','--out',str(base)],180)
        fn='censorship_study.csv'
        old=r.entry(r.rc+folder+'/'+fn).decode('utf-8-sig').splitlines()
        new=(base/fn).read_text(encoding='utf-8-sig').splitlines()
        r.must(new==old and len(old)>1,folder+' table')
        r.report(folder,n=n,rows=len(old)-1,fields=len(old[0].split(',')),matched_csv=True,horizon=20000,rows_sha256=r.sha('\n'.join(new).encode()))
if __name__=='__main__':
    with r.tempdir() as d:run(Path(d))
    independent()
