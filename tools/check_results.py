"""Independent checks for restart, policy, CometBFT and scheduling results.
Usage: python tools/check_results.py [--base-only]. No networking or credentials.
"""
from pathlib import Path
import collections,hashlib,math,statistics as st,itertools as it,json,csv,base64,argparse
base=Path(__file__).resolve().parents[1]
ev=base/'evidence';tables=ev/'tables'
def need(ok,msg):
    if not ok:raise ValueError(msg)
def lines(name):
    return [json.loads(s) for s in (ev/name).read_text(encoding='utf-8-sig').splitlines() if s.strip()]
def data(file):
    with (ev/file).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def table(name,rows):
    with (tables/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0]);w.writeheader();w.writerows(rows)
def q(a,p):return sorted(a)[math.ceil(p*len(a))-1] if a else None
def med(rows,k):return st.median([x[k] for x in rows if x[k]!=None]) if any(x[k]!=None for x in rows) else None
def recovery():
    h=json.loads((ev/'previous_1190.json').read_text())
    a,b,c,d=h['historical']['v1_events']
    need([a['height'],b['height'],c['height'],d['height']]==[1189,1190,None,1191] and
         c['ts_ms']-b['ts_ms']==1 and c['error']=='EPERM','archived anomaly')
    prior=h['trials']
    holds=[r for r in prior if r['reader'] in ('allow','deny') and not r['continue_before_restart']]
    need(len(holds)==9 and all(t['memory_after_1190']==[1190]*4 and t['reload']==[1189,1190,1190,1190]
         and t['next_proposer']==['v1','v4','v4','v4'] for t in holds),'old immediate restart')
    raw=lines('faults.ndjson')
    need(raw[0]['root_match'] and raw[0]['auth_match'] and raw[0]['post_restart_height']==3 and raw[1]['commits_matched']==4756,'small cases')
    trials=raw[2:]
    need(len(trials)==21 and len(set((r['repeat'],r['handle'],r['restart']) for r in trials))==21,'fault count')
    for r in trials:
        need(r['recovered']==1190 and r['post_restart']==1191 and r['identical_files']==4 and
             r['authorization_match'] and r['unique_observation'] and r['next_proposer']=='v4','recovery')
        hard=r['handle'] in ('allow','deny')
        need(r['blocked_drive']==r['replayed']==hard and r['readiness_before_restart']!=hard and
             r['v1_pre_restart']==(1189 if hard else 1190),'readiness boundary')
        if hard:need(r['error_code']=='EPERM' and r['retries']==4,'persistent')
        elif r['handle']=='transient':need(r['error_code']==None and 1<=r['retries']<=4,'transient')
        else:need(r['retries']==0,'control')
    table('restart.csv',trials)
    store=lines('storage.ndjson')[1:]
    need(len(store)==11 and all(r['ready']==r['terminal_exact']==(r['check'] in
        ('clean','missing_image','unreported_last_decision')) for r in store),'storage negatives')
    pairs=lines('pairs.ndjson')[1:]
    need(len(pairs)==12,'six pairs')
    clean=lines('clean.ndjson')
    need(clean[-1]['matching_files'] and clean[-1]['next_proposer']=='v1','second restart')
    for r in pairs+clean[1:2]:
        need(r['matching_records']==8000 and r['matching_terminal_files']==4 and r['proposer_counts']['v1']==1911
          and r['steady_state_window']=={'first_height':2,'opportunities':1999}
          and r['inclusion_delay_heights']==dict(p50=11,p95=29,p99=32,max=32),'history')
        need(r['readbacks']==(8000 if r['revision'] else None),'readback count')
        need(all(v['rename_errors']==0 and v['retries']==0 for v in r['replicas']),'unexpected persistence issue')
    paired=[]
    for k in range(1,7):
        both=[r for r in pairs if r['pair']==k]
        need([r['revision'] for r in both]==[k%2==0,k%2!=0],'order')
        a,b=sorted(both,key=lambda r:r['revision'])
        need(a['state_root']==b['state_root'] and a['authorization_hash']==b['authorization_hash'],'pair state')
        x,y=a['elapsed_ms'],b['elapsed_ms']
        paired.append(dict(pair=k,old_first=int(k%2!=0),old_s=x/1e3,new_s=y/1e3,delta_s=(y-x)/1e3,
         percent=100*(y/x-1),old_blocks_s=2e6/x,new_blocks_s=2e6/y,old_v1_p99=a['replicas'][0]['intercommit_ms'][2],
         new_v1_p99=b['replicas'][0]['intercommit_ms'][2],log_bytes=b['replicas'][0]['journal_bytes']))
    table('elapsed.csv',paired)
    l=lines('longrun.ndjson')
    need(l[-1]['all_restored'] and l[-1]['height']==10000,'long restart')
    for key in ['records_checked','terminal_hash','state_root','allocation','trace_hash','weights']:
        need(l[1][key]==l[2][key],'long paired '+key)
    need(l[2]['records_checked']==40000,'replica-heights')
    sem=lines('semantics.ndjson')
    need(len(sem)==15 and all(r['pass'] for r in sem),'admission tests')
    for r in sem[-2:]:
        need(r['quorums']==math.comb(r['n'],r['q']) and all(v==(r['quorums'] if k=='digest' else 1)
             for k,v in r['unique'].items()),'certificate representations')
    return dict(prior_failed=len(holds),faults=len(trials),persistent=sum(r['blocked_drive'] for r in trials),
        transient=sum(r['handle']=='transient' for r in trials),storage_tests=len(store),withheld=sum(not r['ready'] for r in store),
        terminals=clean[1]['matching_terminal_files'],longrun=l[2]['records_checked'],
        semantics=len(sem)-2,medians={k:med(paired,k) for k in list(paired[0])[2:]})
def comet(diag):
    path='verification' if diag else 'comet'
    runs=lines(path+'/summary.ndjson')
    arms='AD' if diag else 'PAD'
    need(len(runs)==12*len(arms),'CometBFT count')
    need(len(set((r['arm'],r['rep'],r['rate']) for r in runs))==len(runs),'duplicate')
    design=set(it.product(arms,[0,8,32,64],[1,2,3]))
    for r in runs:
        rep,arm,rate=r['rep'],r['arm'],r['rate'];design.remove((arm,rate,rep))
        prefix=f'{path}/{rep}_{arm}_{rate}'
        blocks=data(prefix+'_blocks.csv')
        tx=data(prefix+'_tx.csv') if rate else []
        n=int(rate*8)
        need(r['seconds']==8 and r['tip_block_and_app_hash_agree'] and r['native_power']==1,'network agreement')
        need(n==r['sent']==len(tx)==r['observed']==r['check_ok']==sum(int(t['user']) for t in blocks),'observations')
        lookup={int(t['h']):t for t in blocks}
        need(list(lookup)==list(range(int(blocks[0]['h']),r['common_tip']+1)),'block coverage')
        need([int(x['index']) for x in tx]==list(range(n)),'request coverage')
        counts=collections.Counter(int(x['height']) for x in tx)
        for x in tx:
            need(x['code']=='0' and x['observed_ms']==lookup[int(x['height'])]['t_ms'],'tx timing or result')
            need(abs(float(x['latency_ms'])-float(x['observed_ms'])+float(x['dispatch_ms']))<.0011,'dispatch accounting')
        lat=[float(x['latency_ms']) for x in tx]
        need(all(q(lat,k/100)==r[f'p{k}_ms'] for k in (50,95,99)),'latency quantile')
        window=[b for b in blocks if 0<float(b['t_ms'])<=8000]
        need(sum(float(t['observed_ms'])<=8000 for t in tx)==r['by_deadline']==8*r['rate_observed'],'cutoff')
        need(len(window)==r['blocks'] and st.median(int(b['block_bytes']) for b in window)==r['bytes_block_median'],'sizes')
        need(st.median(int(b['marker_bytes']) for b in window)==r['bytes_marker_median'],'marker size')
        pred=match=total=0
        for i,b in enumerate(blocks):
            cnt=int(b['user']);total+=cnt
            need(cnt==counts[int(b['h'])] and int(b['data_bytes'])==727*cnt+int(b['marker_bytes']),'input or data bytes')
            if arm=='P':need(b['marker_bytes']==b['event_base64_bytes']=='0','payload baseline')
            else:
                need(base64.b64decode(b['app_hash']).hex().upper()==b['marker_root'] and total==int(b['accepted_ids']),'event commitment')
                if i and int(b['commit_round'])==0:
                    pred+=1;match+=blocks[i-1]['predicted_next']==b['proposer']
        need(pred==r['round0_comparisons'] and match==r['round0_matches'] and (arm!='D' or pred==match),'initial choice')
        need(r['last_event_b64']==int(blocks[-1]['event_base64_bytes']),'event length')
        if diag:
            cs=data(prefix+'_counts.csv')
            final=[x for x in cs if x['height']==x['tip']]
            need(len(final)==4 and all(int(x['accepted'])==n for x in final),'verification counters')
            for k in r:
                if k.startswith(('ns_','calls_','failures_')) and k!='calls_per_item_replica':
                    need(r[k]==sum(int(x[k]) for x in final),'recomputed '+k)
            need(sum(v for k,v in r.items() if k.startswith('ns_'))/4e6==r['mean_ms_per_replica'],'verification total')
    cells=[];report={}
    for rate in [0,8,32,64]:
        for rep in range(1,4):
            need(len(set(r['inputs_sha256'] for r in runs if r['rate']==rate and r['rep']==rep))==1,'unmatched inputs')
        for arm in arms:
            a=[x for x in runs if x['arm']==arm and x['rate']==rate]
            keys=['rate_observed','p50_ms','p95_ms','p99_ms','bytes_block_median','bytes_marker_median',
                 'blocks_s','last_event_b64']
            if diag:keys+=['mean_ms_per_replica','calls_per_item_replica']+[k for k in a[0] if k.startswith(('calls_','ns_','failures_')) and k!='calls_per_item_replica']
            cells.append(dict(arm=arm,rate=rate,runs=len(a),sent=sum(r['sent'] for r in a),observed_8s=sum(r['by_deadline'] for r in a),
                **{k:med(a,k) for k in keys}))
    for arm in arms:
        a=[x for x in runs if x['arm']==arm]
        report[arm]={k:sum(r[k] for r in a) for k in ('sent','observed','by_deadline','round0_comparisons','round0_matches')}
    table(path+'.csv',cells)
    if not diag:
        times=[v for x in lines('comet.ndjson') if x['case']=='verification' for v in x['ns_per_call']]
        need(len(times)==21,'microbenchmark')
        report['microseconds']=[v/1000 for v in [min(times),st.median(times),max(times)]]
    return report

def scheduler():
    runs=lines('schedule/summary.ndjson')
    need(len(runs)==30,'schedule count')
    arms=['RR','history','oracle','docket','lowcap']
    design=set(it.product(['uniform','asymmetric'],arms,[1,2,3]))
    every={}
    for r in runs:
        key=r['scenario'],r['arm'],r['rep']
        design.remove(key)
        a=data('schedule/%s_%s_%s.csv'%key)
        every[key]=a
        need([int(x['h']) for x in a]==list(range(1,97)),'scheduler coverage')
        need(all(len(set(x['signers'].split()))>=3 for x in a),'observed quorum')
        need(sum(int(x['claims']) for x in a)==(0 if r['arm']=='oracle' else 96),'claims')
        need(all(int(x['round'])==int(key[0]=='asymmetric' and int(x['h'])%5==0 and x['first']=='v1') for x in a),'absence')
        authors=[x['author'] for x in a]
        need(r['first_round']==sum(x['round']=='0' for x in a) and r['authors']==collections.Counter(authors),'authors')
        need(max(len(list(itm)) for k,itm in it.groupby(authors))==r['longest_run'],'run')
        need(authors[:48].count('v1')==r['v1_first_half'] and authors[48:].count('v2')==r['v2_second_half'],'split point')
        t=[float(x['elapsed_ms']) for x in a]
        need(q(t,.50)==r['median_ms'] and q(t,.99)==max(t)==r['p99_ms'],'timing')
    summary=[]
    for cond in ['uniform','asymmetric']:
        for arm in arms:
            a=[x for x in runs if x['scenario']==cond and x['arm']==arm]
            summary.append(dict(scenario=cond,rule=arm,**{k:med(a,k) for k in ('first_round','median_ms','p99_ms','v1_first_half','v2_second_half','longest_run')}))
        for rep in [1,2,3]:
            for h in range(96):
                events=[every[(cond,arm,rep)][h] for arm in arms]
                need(len(set(e['work_id'] for j,e in enumerate(events) if j!=2))==1,'common claims')
                for k in ['first','author','round']:
                    need(events[2][k]==events[3][k],'equal-weight control')
    table('scheduler.csv',summary)
    return dict(runs=len(runs),heights=96*len(runs),direct_matches=576)
def abrupt():
    records=lines('crash.ndjson')
    cases=[r for r in records if r['case']=='abrupt_exit']
    need(len(cases)==21,'interruption cases')
    phases=['intent','journal','staged','renamed','checked','observed','published']
    design=set(it.product(phases,[1,2,3]))
    for r in cases:
        key=r['cut'];design.remove((key,r['repeat']))
        need(r['before']==(1189 if key in phases[:3] else 1190) and r['peer_height']==1190,'interruption phase')
        need(r['local_only_ready']==(key!='intent') and r['offline_verified_candidate']==(key=='intent'),'evidence')
        need(r['unique_observation'] and r['replayed_notification']==(key!='published') and
             r['exact_image'] and r['ready_after_two_starts'] and r['agreement_height']==1191 and
             r['next_author']=='v4','resumption')
    [ctrl]=[r for r in records if r['case']=='offline_negatives']
    need(len(ctrl['cases'])==6,'negative peers')
    table('interruptions.csv',cases)
    return dict(trials=len(cases),local_only=sum(r['local_only_ready'] for r in cases),rejected=len(ctrl['cases']))
def extra():
    out={}
    for name,n in [('quorums',114),('delivery',12)]:
        a=lines(name+'/pairs.ndjson')
        need(len(a)==n==len(set(r['job']['id'] for r in a)),'diagnostic count')
        stats={arm:collections.Counter() for arm in ['old','new']}
        for r in a:
            obs={}
            for e in r['rows']:
                z=e['audit'];obs[z['arm']]=z
                stats[z['arm']].update(z['counts'])
                need(z['errors']==sum(v for k,v in z['counts'].items() if k.startswith(('SEND_REJECTED','AUTO_DRIVE_ERROR'))),'delivery accounting')
            if name=='quorums':
                a1,b1=[obs[k]['certView'] for k in ['old','new']]
                need(all(a1[k]==b1[k] for k in ('core','root','author')),'body projection')
                one,two=[x['proof'][0] for x in [a1,b1]]
                need(one['id']==two['id'] and (one['signers']==two['signers'])==(a1['digest']==b1['digest'])==r['match'],'witness dependence')
            else:need(r['match'],'empty block delivery')
        out[name]=dict(pairs=len(a),differ=sum(not r['match'] for r in a),by_arm=stats)
    return out
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--base-only',action='store_true')
    args=p.parse_args()
    tables.mkdir(parents=True,exist_ok=True)
    report=dict(recovery=recovery(),engine=comet(False),comparison=scheduler())
    if not args.base_only:report.update(verification=comet(True),interruption=abrupt(),**extra())
    (tables/'cross_checks.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
    print(json.dumps(report))
