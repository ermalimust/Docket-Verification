"""Independent checks for the two event-log implementations and balanced triples.
Only uses public recorded evidence and the reference hashes. No original archive needed.
"""
import sys,argparse,json,csv,io,gzip,itertools,math
from pathlib import Path
from collections import Counter,defaultdict
from statistics import median
from check_clients import ROOT,require as ok,digest as sha,export,arm,read_csv,q
from check_pairs import trace
d=ROOT/'evidence'
def stream(path):
    return [json.loads(v) for v in path.read_bytes().splitlines() if v.strip()]
def read(path):return json.loads(path.read_bytes())
def source():
    hashes={i.relative_to(ROOT/'code/guarded/experiments').as_posix():sha(i.read_bytes())
            for i in (ROOT/'code/guarded/experiments').rglob('*.mjs')}
    keys=[k for k,h in hashes.items() if sha((ROOT/'code/experiments'/k).read_bytes())!=h]
    ok(len(hashes)==11 and keys==['code/bft_prototype/replica.mjs'],'guarded code scope')
    return hashes
def events():
    prefix,x,y,*trials=stream(d/'event_io.ndjson')
    ok(prefix==dict(case='checkpoint',commits_matched=4756),'initial prefix')
    for path,hdr,version in [('experiments',x,'measured'),('guarded/experiments',y,'guarded')]:
        ok(hdr['sha']==sha((ROOT/'code'/path/'code/bft_prototype/replica.mjs').read_bytes()) and
           hdr['source']==version and hdr['case']=='event_source','supply chain')
    probes=('control','intent','installed','receipt','after','partial','event_outage')
    versions=('measured','guarded')
    ok(Counter((x['repeat'],x['source'],x['probe']) for x in trials)==
       Counter(itertools.product((1,2,3),versions,probes)),'fault coverage')
    for x in trials:
        a=x['source'];p=x['probe']
        ok(x['case']=='event_io' and x['peer_height']==1190 and x['restarts']==2,'test shape')
        old=a=='measured'
        ready=(p=='control' or (old and p in {'receipt','after','partial'}))
        ok(x['initial_ready']==ready and x['refused_drive']==(not ready),'status and drive')
        ok(x['before_restart']==(1189 if old and p in {'intent','event_outage'} else 1190),'installed version')
        if not ready:
            step={'intent':'decision_event','installed':'readback','event_outage':'decision_event' if old else 'readback'}.get(p,'commit_event')
            ok(x['stage']==step,'stage '+str(x))
        ok(x['receipt_before_restart']==(None if p=='partial' else int(p in ['control','after'])),'pre-existing receipt')
        if p=='partial' or (p=='intent' and old):
            ok(x['startup']=='refused' and x['final']==None,'withheld restart')
        elif p=='event_outage' and old:
            ok(x['startup']=='stale' and x['final']==1189 and x['local_proposer']=='v1' and x['peer_proposer']=='v4','lost observation stream')
        else:
            ok((x['startup'],x['observations'],x['images'],x['final'],x['next_author'],x['matching_records'])==
               ('recovered',1,4,1191,'v4',4764),'recovery')
            ok(x['reconstructed']==(p not in ['control','after']),'replay exactly once')
    table=[]
    for a,p in itertools.product(versions,probes):
        cells=[v for v in trials if v['source']==a and v['probe']==p]
        table.append(dict(version=a,probe=p,n=len(cells),ready_before=sum(v['initial_ready'] for v in cells),
             blocked_drive=sum(v['refused_drive'] for v in cells),
             installed_1190=sum(v['before_restart']==1190 for v in cells),
             stale=sum(v['startup']=='stale' for v in cells),refused_restart=sum(v['startup']=='refused' for v in cells),
             restarted_1190=sum(v['startup']=='recovered' for v in cells),
             one_receipt=sum(v.get('observations')==1 for v in cells),regenerated=sum(v.get('reconstructed',False) for v in cells),
             finished_1191=sum(v['final']==1191 for v in cells)))
    return table
def windows():
    hdr,*raw=stream(d/'guarded/windows.ndjson')
    ok(hdr['test']=='fixture' and hdr['height']==1189 and hdr['replicas']==4,'Windows test setup')
    ok(sha((ROOT/'code/hold_gate.mjs').read_bytes())==hdr['barrier'] and
       sha((ROOT/'tools/live_windows.py').read_bytes())==hdr['script'],'gate or demo drift')
    for name,folder in [('measured','experiments'),('guarded','guarded/experiments')]:
        ok(sha((ROOT/'code'/folder/'code/bft_prototype/replica.mjs').read_bytes())==hdr['replica_source'][name],'replica changed')
    cases=[('measured','DECIDED'),('guarded','DECIDED'),('guarded','COMMITTED'),('guarded','rename'),('guarded','normal')]
    ok(Counter((q['source'],q['site'],q['repeat']) for q in raw)==
       Counter((arm,key,i) for arm,key in cases for i in range(1,4)),'trial coverage')
    for q0 in raw:
        site=q0['site']
        first=q0['source']=='measured'
        ok(q0['test']=='windows_sharing' and q0['others']==1190 and q0['restarts']==2,'comparison')
        ok(q0['installed']==(1189 if site=='rename' or first else 1190) and q0['recorded']==(1189 if first else 1190),'persistence')
        ok(q0['halted']==(site!='normal') and bool(q0['code'])==(site!='normal'),'I/O error')
        if first:
            ok(q0['next_local']=='v1' and q0['next_peer']=='v4' and q0['outcome']=='stale' and not q0['advanced'],'first revision')
        else:
            ok(q0['outcome']=='consistent' and q0['next_local']==q0['next_peer']=='v4' and q0['final']==1191 and
               q0['advanced'] and q0['observations']==1,'final version')
    ok(len({q['final_digest'] for q in raw if q['source']=='guarded'})==1,'terminal image')
    return dict(tests=len(raw),consistent=sum(1 for y in raw if y['outcome']=='consistent'),older_stale=sum(1 for y in raw if y['outcome']=='stale'))
def functional():
    h=source()
    reports={}
    for n in ('smoke','storage','clean','faults','cuts','longrun'):
        header,*z=stream(d/'guarded'/(n+'.ndjson'))
        ok(header['test']==n and header['sources']==h and header['case']=='guarded_code','test digest '+n)
        reports[n]=z
    x,=reports['smoke']
    ok(x['root_match'] and x['auth_match'] and x['all_withholding'] and int(x['post_restart_height'])==3,'smoke')
    z=reports['storage']
    ok(len(z)==len({v['check'] for v in z})==11 and
       {v['check'] for v in z if v['ready']}=={'clean','missing_image','unreported_last_decision'},'storage')
    x,y=reports['clean']
    ok(x['matching_records']==x['readbacks']==8000 and x['matching_terminal_files']==4 and
         y['restored']==2000 and y['matching_files'],'clean')
    prefix,*handles=reports['faults']
    ok(prefix['commits_matched']==4756 and len(handles)==21,'file-sharing count')
    ok(len({(v['repeat'],v['handle'],v['restart']) for v in handles})==21,'case identity')
    for v in handles:
        f=v['handle'] in ['allow','deny']
        ok(v['unique_observation'] and v['recovered']==1190 and v['post_restart']==1191 and
           v['next_proposer']=='v4' and v['authorization_match'] and v['identical_files']==4,'file sharing recovery')
        ok(v['readiness_before_restart']!=f and v['blocked_drive']==v['replayed']==f and
           (v['retries']==4 if f else v['retries']>=1 if v['handle']=='transient' else v['retries']==0),'retry count')
    ok(sum(v['replayed'] for v in handles)==9,'exhausted retries')
    prefix,neg,*cuts=reports['cuts']
    ok(prefix['commits_matched']==4756 and neg['case']=='offline_negatives' and len(neg['cases'])==6,'cut controls')
    ok(Counter((v['cut'],v['repeat']) for v in cuts)==Counter(itertools.product(
        ('intent','journal','staged','renamed','checked','observed','published'),(1,2,3))),'cut positions')
    for v in cuts:
        ok(v['next_author']=='v4' and v['agreement_height']==1191 and v['exact_image'] and
           v['unique_observation'] and v['ready_after_two_starts'],'abrupt recovery')
        ok(v['offline_verified_candidate']==(v['cut']=='intent') and
           v['local_only_ready']==(v['cut']!='intent') and v['replayed_notification']==(v['cut']!='published'),'cut type')
    a,b,c=reports['longrun']
    ok(a['revision']==False and b['revision']==True and a['records_checked']==b['records_checked']==40000,'long pair')
    ok(all(a[k]==b[k] for k in ('terminal_hash','state_root','trace_hash','allocation','activation_proposer','weights')),'long match')
    ok(c['height']==10000 and c['all_restored'],'long reopen')
    return dict(storage=len(z),handles=len(handles),cuts=len(cuts),negative_peers=len(neg['cases']),
        clean_comparisons=x['matching_records'],long_comparisons=b['records_checked'],post_restart=c['height'])
def triples(base,partial=False):
    plan=read(base/'plan.json')
    p=plan['pilot']
    labels=['old','new','guard']
    kinds=['historical','empty','filled','rate100','rate200']
    ok(plan['guarded']==source() and set(plan['labels'])==set(labels),'triple sources')
    for k,h in plan['scripts'].items():ok(sha((ROOT/'code'/k).read_bytes())==h,'code changed '+k)
    ok((plan['replicas'],plan['batch'])==(7,16),'replicas')
    ok((plan['seconds'],plan['allowance'])==((2,15) if p else (32,45)),'duration')
    if not p:
        design=Counter((x['workload'],x['arms']) for x in plan['jobs'])
        orders=[','.join(s) for s in itertools.permutations(labels)]
        ok(design==Counter(itertools.product(kinds,orders)),'order design')
        ok(Counter((x['workload'],x['rep']) for x in plan['jobs'])==Counter(itertools.product(kinds,range(1,7))),'repetitions')
    results=stream(base/'triples.ndjson')
    ok([v['job'] for v in results]==plan['jobs'][:len(results)],'job order')
    ok(partial or len(results)==len(plan['jobs']),'partial data')
    if not partial:ok(not p,'pilot cannot serve as final estimates')
    records=[]; comparisons=[]; input_ids=set()
    for entry in results:
        j=entry['job'];k=j['workload'];cases=entry['rows']
        client=k.startswith('rate')
        ok([v['arm'] for v in cases]==j['arms'].split(',') and len(cases)==3,'arms')
        if client:
            ok(len({(v['auth'],v['input_hash']) for v in cases})==1,'client identity')
            ok(cases[0]['input_hash'] not in input_ids,'reused client data')
            input_ids.add(cases[0]['input_hash'])
        else:ok(len({v['authorization_hash'] for v in cases})==1,'authorization')
        columns={}
        for pos,sm in enumerate(cases,1):
            a=sm['arm']
            rec=dict(id=j['id'],workload=k,rep=j['rep'],arm=a,position=pos,rate=None,elapsed_ms=None,
                p50_ms=None,p99_ms=None,items=None,by_deadline=None,observed=None,at_1s=None,common_accepted=None,
                cohort1_p99=None,cohort2_p99=None,cohort3_p99=None,cohort4_p99=None,
                readbacks=None,trace=None,round_changes=None,shared_heights=None)
            if client:
                b=arm(base,plan,j,sm)
                ok(b['delivery_exceptions']==0,'unexpected client delivery error')
                shots=read_csv(base,j['id'],'shots',sm)
                for t in range(1,5):
                    span=plan['seconds']*250
                    group=[v for v in shots if (t-1)*span<=float(v['target_ms'])<t*span]
                    ok(len(group)==j['rate']*span/1000,'cohort')
                    lat=[float(v['latency_ms']) for v in group if v['observed_ms']]
                    rec['cohort'+str(t)+'_p99']=q(lat,.99)
                rec.update(rate=b['observed_rate'],p50_ms=b['p50'],p99_ms=b['p99'],items=b['items'],
                    by_deadline=b['by_deadline'],observed=b['final'],at_1s=b['at_1s'],common_accepted=b['common_accepted'],
                    round_changes=b['round_changes'],shared_heights=b['common'])
            elif k=='historical':
                ok(sm['matching_records']==8000 and sm['matching_terminal_files']==4 and
                   sm['readbacks']==(None if a=='old' else 8000) and sm['revision']==(a!='old'),'history')
                ok(len(sm['replicas'])==4 and not any(v['rename_errors'] or v['retries'] for v in sm['replicas']),'historical errors')
                ok(sm['replicas'][0]['id']=='v1','separate latency clock')
                b=sm['replicas'][0]['intercommit_ms']
                rec.update(rate=2000000/sm['elapsed_ms'],elapsed_ms=sm['elapsed_ms'],p50_ms=b[0],p99_ms=b[2],
                           readbacks=sm['readbacks'],trace=sm['state_root'],shared_heights=2000)
            else:
                z=sm['audit']
                ok(sm['n']==7 and sm['network']=='LAN' and sm['strategy']=='B4_FULL' and sm['case_id']==j['case_id'],'fixed workload')
                ok(z['arm']==a and z['end']==(10 if p else 520 if k=='empty' else 320),'fixed length')
                ok(z['start']==(3 if p else 21) and sm['batch']==(0 if k=='empty' else 3 if p else 32),'fixed batch')
                raw=gzip.decompress((base/(j['id']+'_'+a+'.csv.gz')).read_bytes())
                f=io.BytesIO(('# '+sm['case_id']+' '+a+'\n').encode()+raw)
                trace(f,sm)
                ok(f.read(1)==b'' and not z['sticky'] and not z['overdue'] and z['images']==1 and not z['retries'],'trace')
                rec.update(rate=sm['throughput']['blocks_per_s' if k=='empty' else 'work_admissions_per_s'],
                    elapsed_ms=z['wallSpanMs'],p50_ms=z['p50'],p99_ms=z['p99'],items=z['first_rate_items'],
                    readbacks=z['readbacks'],trace=z['trace'],round_changes=z['timeout_heights'],shared_heights=z['end'])
            records.append(rec);columns[a]=rec
        comparison=dict(id=j['id'],workload=k,rep=j['rep'],order=j['arms'],
                        trace_equal=None if client else len({v['trace'] for v in columns.values()})==1)
        for before,after in [('old','new'),('old','guard'),('new','guard')]:
            x=columns[before];y=columns[after];title=after+'_vs_'+before
            for col in ['elapsed_ms','rate','p99_ms','cohort4_p99','at_1s']:
                u=x[col];v=y[col]
                comparison[title+'_'+col+'_difference']=v-u if v!=None and u!=None else None
                comparison[title+'_'+col+'_percent']=100*(v-u)/u if u and v!=None else None
        comparisons.append(comparison)
    sums=[]
    for k in kinds:
        for a in labels:
            z=[t for t in records if t['workload']==k and t['arm']==a]
            if not z:continue
            line=dict(workload=k,arm=a,repetitions=len(z))
            for col in ('items','by_deadline','observed','common_accepted','at_1s','readbacks','shared_heights','round_changes'):
                line[col]=None if z[0][col] is None else sum(y[col] for y in z)
            for col in ('rate','elapsed_ms','p50_ms','p99_ms','cohort1_p99','cohort2_p99','cohort3_p99','cohort4_p99'):
                values=[v[col] for v in z if v[col]!=None]
                for fun in [min,median,max]:line[col+'_'+fun.__name__]=fun(values) if values else None
            sums.append(line)
    if not partial:ok(len(records)==90 and len(comparisons)==30 and len(sums)==15,'balanced design')
    return records,comparisons,sums
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--progress',type=Path)
    parser.add_argument('--events',action='store_true')
    parser.add_argument('--windows',action='store_true')
    parser.add_argument('--functional',action='store_true')
    opt=parser.parse_args()
    if opt.events:print(events());return
    if opt.windows:print(windows());return
    if opt.functional:print(functional());return
    if opt.progress:
        rows,cmp,tot=triples(opt.progress,True)
        print(len(cmp),'triples and',len(rows),'arms checked')
        print([(v['id'],v['trace_equal']) for v in cmp])
        for x in tot:print(x['workload'],x['arm'],x['repetitions'],x['rate_median'],x['p99_ms_median'],x['observed'])
        return
    table=d/'tables'
    table.mkdir(exist_ok=True)
    ev=events()
    ok(len(ev)==14,'event cells')
    funcs=functional()|dict(windows=windows())
    raw,cmp,agg=triples(d/'triples')
    for name,rows in [('event_guard',ev),('triple_runs',raw),('triple_differences',cmp),('triple_summary',agg)]:
        export(table/(name+'.csv'),rows)
    print('event cases',sum(t['n'] for t in ev),'functional',funcs,'triple runs',len(raw),'non-client traces matched',
          sum(x['trace_equal'] is True for x in cmp))
    for x in agg:
        print(x['workload'],x['arm'],x['repetitions'],x['rate_median'],x['p99_ms_median'],x['observed'])
if __name__=='__main__':main()
