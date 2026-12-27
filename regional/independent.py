"""Second calculation directly from the compressed Docket per-attempt records.
Standard library only. Run this after the kit's native audit. Does not import any kit module.
Given one complete experimental root, write the independently reconstructed figures outside it.
"""
import json,gzip,hashlib,sys,statistics,math,csv,base64
from pathlib import Path
from collections import Counter
def need(b,label):
    if not b:raise ValueError(label)
def read(path):return json.loads(path.read_bytes())
def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def encoded(path,sha):
    need(digest(path)==sha,'digest '+path.name)
    return json.loads(gzip.decompress(path.read_bytes()))
def pct(x):
    return sorted(x)[(99*len(x)+99)//100-1]/1000 if len(x)>0 else None
def records(path):return [json.loads(x) for x in path.read_bytes().splitlines()]
def table(path,rows):
    cols=list(dict.fromkeys(j for row in rows for j in row))
    with path.open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=cols,lineterminator='\n');w.writeheader();w.writerows(rows)
def single(a,r):
    rate=a['rate'];window=1000000*a['seconds'];planned=rate*a['seconds']
    replies=r['Response'];blocks=r['Blocks']
    need(len(replies)==planned and r['Lanes']==32 and r['DrainSeconds']==25,'sender bounds')
    n=Counter(v[2] for v in replies);obs={};nby=Counter();post=Counter()
    need(all(c>=-3 for _,_,c in replies),'unknown sender state')
    for i,(sent,ack,code) in enumerate(replies):
        if code==-3:need(sent==ack==-1,'unsent metrics')
        else:need(0<=sent<window and ack>=sent,'sender cutoff')
    for b in blocks:
        btime=b['Us']
        need(btime<=window+25*10**6,'follow-up limit')
        for idx in b['Users'] or []:
            need(0<=idx<planned and idx not in obs,'duplicate or unknown item')
            sent,ack,c=replies[idx]
            need(c in (-1,0) and 0<=sent<=btime,'invalid transaction observation')
            obs[idx]=btime
            (nby if btime<window else post)[b['Height']]+=1
    lat_us=[t-replies[i][0] for i,t in obs.items()]
    observed=len(obs);sent=planned-n[-3];by=sum(nby.values())
    okmissing=sum(1 for i,v in enumerate(replies) if v[2]==0 and i not in obs)
    unknownseen=sum(replies[i][2]==-1 for i in obs)
    e=dict(planned=planned,unissued=n[-3],sent=sent,ok=n[0],unknown=n[-1],rejected=sent-n[0]-n[-1],by=by,observed=observed,after_window=sum(post.values()),ok_missing=okmissing,unknown_seen=unknownseen,late_rounds=sum(b['Round']>0 for b in blocks),commits=len(blocks),queries_failed=r['PollErrors'],p99_ms=pct(lat_us),all_p99_ms=pct(lat_us) if planned==observed else None)
    need(observed==n[0]-okmissing+unknownseen==by+e['after_window'],'observation reconciliation')
    for k,v in e.items():need(a['stats'][k]==v,'metric '+k+' in '+a['file'])
    need(round(by/a['seconds'],6)==a['stats']['observed_s'],'window rate')
    need(round(sent/a['seconds'],6)==a['stats']['dispatch_s'],'dispatch rate')
    return dict(index=a['index'],rep=a['rep'],rate=rate,arm=a['arm'],seconds=a['seconds'],**e,window_tps=by/a['seconds'],sent_tps=sent/a['seconds'],max_ms=max(lat_us)/1000 if lat_us else None,at_least_10s=sum(t>=10000000 for t in lat_us),fixture=a['fixture'],trace_sha256=a['sha256'])

def recovery(a,r):
    tag=a['case']
    limit=len(r['blocks'])
    need(tag==r['scenario'] and len(r['genesis'])==4 and len(r['commits'])==limit>=5,'recovery inputs')
    path=json.loads(base64.b64decode(r['blocks'][4]['block']['data']['txs'][0],validate=True))['Path']
    decision=int(r['commits'][4]['round'])
    e=dict(heights=limit,creation=len(path),decision=decision)
    for j,c in enumerate(path):
        need(c['Body']['Base']['Height']==5 and c['Body']['Round']==j and len({v['Signer'] for v in c['Votes']})>=3,'height-5 proof threshold')
    for k,v in e.items():need(a['stats'][k]==v,'recovery metric '+k)
    genesis=[v['address'] for v in r['genesis']]
    def signers(h):
        c=r['commits'][h-1]
        need(int(c['height'])==h and r['blocks'][h-1]['block_id']==c['block_id'],'corresponding block')
        ids=[genesis.index(v['validator_address']) for v in c['signatures'] if v['block_id_flag']==2]
        need(len(set(ids))==len(ids)>=3,'equal-vote threshold')
        return sorted(ids)
    def roles(ids):return ' '.join('v'+str(q+1) for q in sorted(ids))
    for height in range(1,limit+1):signers(height)
    e['height5_voters']=roles(signers(5));e['height5_block']=r['commits'][4]['block_id']['hash']
    act=r['actions']; events={v['action']:v for v in act}
    e.update(index=a['index'],case=tag,rep=a['rep'],quarantine=int('quarantined' in events),trace_sha256=a['sha256'])
    need(a['stats']['quarantined']==e['quarantine'],'quarantine count')
    if e['quarantine']:
        z=events['quarantined']
        need(z['status']!=0 and z['signer_unchanged'] and 'restore-identical' in events and z['fault_sha256']!=z['original_sha256'],'quarantine condition')
    if tag in ('cohort-fast','mixed-cohort'):
        stopped=events['all-stopped']['sealed']
        before=events['decided-before-return']
        cut=[i['guard']['Head']['Entries'][-1] for i in stopped]
        need(len(stopped)==3 and len(before['members'])==3 and before['h']==5 and sum(bool(i['Lock']) for i in cut)==2,'split before restart')
        need(all(i['Height']==5 and i['Round']==0 and i['Kind']=='timeout' for i in cut),'sealed timeouts')
        need(before['at_ms']<events['restart']['at_ms'] and events['restart']['node'] not in before['members'],'fourth validator returned early')
        e.update(together=len(stopped),with_lock=2,commit_before_return=before['h'],after_reconnect_ms=round(before['at_ms']-events['reconnected']['at_ms'],3))
        holders=events['held']['holders'];nil=events['held']['delayed'];absent=events['held']['absent']
        need(signers(5)==sorted(holders+nil)==sorted(before['members'])==sorted(events['reconnected']['members']),'cohort identities')
        need(len(holders)==2 and len(nil)==len(absent)==1 and sorted(holders+nil+absent)==list(range(4)),'cohort partitions')
        need(all(bool(z['Lock'])==(i in holders) and z['LockRound']==(0 if i in holders else -1) for i,z in zip(holders+nil,cut,strict=True)),'lock state')
        need(all(c['pv']['step']==3 for c in stopped) and events['restart']['node']==absent[0],'precommit position and absence')
        e.update(holders=roles(holders),nil_precommit=roles(nil),absent=roles(absent))
        if tag=='mixed-cohort':
            e['proof_held_ms']=round(events['proof-released']['at_ms']-events['proof-held']['at_ms'],3)
            need(e['proof_held_ms']>=1600,'gate')
    if tag=='rolling':
        seq=r['rolling']
        need(len(seq)==8 and Counter(z['peer'] for z in seq)=={j:2 for j in range(4)},'rotation')
        need(all(z['voted']>z['absent'] for z in seq),'return signature')
        need(all(z['peer'] not in signers(z['absent']) and z['peer'] in signers(z['voted']) for z in seq),'rolling commit signer')
        e.update(returns=' '.join('v'+str(z['peer']+1)+'@'+str(z['voted']) for z in seq))
    if tag=='lock-conflict':
        participants=events['two-prevotes']['participants']
        votes=[]
        for i in participants:
            q=[z['data']['block_id'] for z in r['events'][i] if z['event']=='signed' and z['h']==5 and z['r']==1 and z['data']['type']==1]
            need(len(q)==1 and q[0]['hash'],'round-1 prevote')
            votes.append(q[0])
        need(len(votes)==2 and votes[0]!=votes[1] and r['target']==participants[1] and votes[1]==r['blocks'][4]['block_id'],'competing prevotes')
        pre=[z['data'] for z in r['events'][r['target']] if z.get('h')==5 and z.get('event')=='signed' and z['r']==0 and z['data']['type']==2]
        need(len(pre)==2 and pre[0]==pre[1] and pre[0]['block_id']==r['commits'][4]['block_id']==votes[1],'original precommit after restart')
        need(pre[0]['validator_address']==genesis[r['target']] and decision==2 and not path,'origin and result')
        e.update(returned_lock_vote_matches_commit=True,repeated_precommit_identical=True,locked_validator=roles([r['target']]),alternative_voter=roles([participants[0]]),alternative_hash=votes[0]['hash'],lock_vote_hash=votes[1]['hash'])
    if tag in ('no-quorum','link-outage'):
        key='partition' if tag=='link-outage' else 'no-quorum'
        e['withheld_ms']=events[key]['interval_ms']
        need(e['withheld_ms']>=1500 and decision==1,'minimum hold')
        if tag=='link-outage':need(events['partition']['connected']==2 and events['partition']['published']==4 and events['partition']['advanced']==False,'relay hold')
        else:need(events['no-quorum']['published']==2,'below quorum')
    return e

def extra_timed(a,r,wire,folder):
    q=r['Response'];b=r['Blocks'];s=a['stats'];d=a['transport'];N=len(q);window=a['seconds']*10**6;rate=a['rate']
    key={k:a[k] for k in ('index','rep','rate','arm')}
    observed={i:z['Us'] for z in b for i in z['Users'] or []}
    sent={i for i,t in enumerate(q) if t[2]!=-3}
    valid={i for i in sent if q[i][2]==0}
    by={i for i,u in observed.items() if u<window}
    done={i for i in valid if q[i][1]<window}
    msg=[]
    def ms(x):return round(x/1000,6)
    def fill(tag,v):
        need(v==s[tag],'quantiles or coverage '+tag+' '+str(key['index']))
        return v
    def p99(xs):return round(pct(list(xs)),6) if xs else None
    dt=[u-q[i][0] for i,u in observed.items()]
    for j in (50,95,99):fill('p'+str(j)+'_ms',sorted(dt)[(j*len(dt)+99)//100-1]/1000 if dt else None)
    ack=[q[i][1]-q[i][0] for i in sent]
    lag=[q[i][0]-i*10**6/rate for i in sent]
    scheduled=[t-i*10**6/rate for i,t in observed.items()]
    fill('dispatch_lag_ms',p99(lag));fill('ack_ms',p99(ack));fill('scheduled_p99_ms',p99(scheduled))
    fill('ok_waiting',len(done-by));fill('ok_by',len(done))
    need(len(sent)+s['unissued']==N and s['observed']==len(observed),'accounting')
    for i in range(N):
        t,rep,c=q[i]
        if c==0 and i in observed:continue
        cause='not_issued' if c==-3 else 'response_unknown' if c==-1 else 'accepted_unseen' if c==0 else 'rejected'
        if c==-3:
            p=i-32
            while p>=0 and q[p][2]==-3:p-=32
            prev=p if p>=0 else None
            late=None if p<0 else int(q[p][1]>=window)
        else:prev=late=None
        msg.append(dict(**key,input_zero_based=i,lane=i%32,scheduled_us=round(i*10**6/rate,5),outcome=cause,result_code=c,send_us=t,reply_us=rep,observed_us=observed.get(i),preceding_input_on_lane=prev,preceding_reply_us=q[prev][1] if prev!=None else None,preceding_reply_at_or_after_cutoff=late))
    busy=sum(x['preceding_reply_at_or_after_cutoff']==1 for x in msg)
    early=sum(x['preceding_reply_at_or_after_cutoff']==0 for x in msg)
    first=sum(x['outcome']=='not_issued' and x['preceding_input_on_lane']==None for x in msg)
    need(busy+early+first==s['unissued'],'lane cutoff reconciliation')
    for lane in range(32):
        seq=[y for y in q[lane::32] if y[2]!=-3]
        need(q[lane::32][:len(seq)]==seq and all(x[1]<=y[0] for x,y in zip(seq,seq[1:])),'synchronous lane')
    detail=dict(**key,plan=N,sent=len(sent),ack_ok_before_window_end=len(done),observed_in_window=len(by),accepted_waiting_at_cutoff=len(done-by),unsent_after_late_reply=busy,unsent_after_early_reply=early,unsent_without_predecessor=first,late_observed=len(observed)-len(by),accepted_unobserved=len(valid-observed.keys()),observation_coverage_pct=100*len(observed)/N,send_coverage_pct=100*len(sent)/N,completion_after_cutoff_ms=ms(max(0,max(observed.values())-window)) if observed else None)
    for tag in ('p50_ms','p95_ms','p99_ms','scheduled_p99_ms','dispatch_lag_ms','ack_ms','ok_waiting_first','ok_waiting_mid','ok_waiting_third','ok_waiting','block_bytes','last_event','blocks','marker_bytes','path_bytes','comparisons','matches','early_p50','late_p50'):
        detail[tag]=s[tag]
    for j,label in enumerate(('ok_waiting_first','ok_waiting_mid','ok_waiting_third','ok_waiting'),1):
        limit=window*j//4
        fill(label,sum(q[i][1]<limit<=observed.get(i,window) for i in valid))
    if a['arm'] in 'DT':need(s['comparisons']==s['matches'],'scheduler check')
    if a['arm']=='T':
        depth=[len(json.loads(base64.b64decode(v['Path'],validate=True))['Path']) for v in b]
        need(all(0<=n<=v['Round'] for n,v in zip(depth,b)),'creation prefix length')
        detail.update(nonempty_paths=sum(t>0 for t in depth),longest_path=max(depth))
    else:detail.update(nonempty_paths=None,longest_path=None)
    resource=dict(**key)
    need(len(wire['resources'])==5,'resource set')
    for i,(start,end) in enumerate(wire['resources']):
        name='load' if i==4 else 'v'+str(i+1);elapsed=end['seconds']-start['seconds']
        need(round(elapsed,5)==d[name+'_sample_s'] and elapsed>0,'sample time')
        resource[name+'_s']=round(elapsed,5)
        for proc in sorted(start['children']):
            a0=start['children'][proc];a1=end['children'][proc]
            use=round((a1['cpu']-a0['cpu'])/elapsed,4)
            wrote=a1['write_bytes']-a0['write_bytes'] if None not in (a1['write_bytes'],a0['write_bytes']) else None
            tag=name+'_'+proc
            need(d[tag+'_cores']==use and d[tag+'_write_bytes']==wrote,'per-process counters')
            resource[tag+'_cores']=use
            resource[tag+'_write_MiB']=None if wrote==None else wrote/1048576
        if i==4:
            resource['sender_cores']=round((end['waited_cpu']-start['waited_cpu'])/elapsed,4)
            need(resource['sender_cores']==d['sender_cores'],'sender CPU')
    for proc in ('app','val'):
        values=[resource['v'+str(i)+'_'+proc+'_write_MiB'] for i in range(1,5)]
        resource['all_'+proc+'_write_MiB']=sum(values) if None not in values else None
        resource['all_'+proc+'_write_KiB_per_observed']=sum(values)*1024/len(observed) if None not in values and observed else None
        resource['all_'+proc+'_cores']=sum(resource['v'+str(i)+'_'+proc+'_cores'] for i in range(1,5))
    return detail,resource,msg

def compare_records(rows,proof,detail):
    for cell,p,diag in zip(rows,proof,detail,strict=True):
        need(cell['index']==p['index']==diag['index'],'cell alignment')
        need(diag['sent']==cell['sent'] and diag['plan']==cell['planned'] and diag['observed_in_window']==cell['by'] and diag['late_observed']==cell['after_window'] and diag['accepted_unobserved']==cell['ok_missing'],'cell proof quantities')


def summary_times(rows):
    paired=[];totals=[]
    rates=sorted({k['rate'] for k in rows})
    for rate in rates:
        lookup={(q['rep'],q['arm']):q for q in rows if q['rate']==rate}
        n=1 if rate==8 else 4
        need(set(lookup)=={(i,a) for i in range(1,n+1) for a in 'PADT'} and sum(r['rate']==rate for r in rows)==4*n,'balanced paired design')
        for i in range(1,n+1):need(len({lookup[i,a]['fixture'] for a in 'PADT'})==1,'same request stream within pairing')
        for arm in 'PADT':
            group=[lookup[i,arm] for i in range(1,n+1)]
            out=dict(arm=arm,rate=rate,trials=n,complete=sum(r['planned']==r['observed'] for r in group))
            for name in ('planned','sent','unissued','by','after_window','observed','unknown','rejected','unknown_seen','ok_missing','commits','queries_failed','late_rounds','at_least_10s'):
                out[name]=sum(r[name] for r in group)
            for name in ('window_tps','sent_tps','p99_ms','all_p99_ms','max_ms'):
                x=[r[name] for r in group if r[name]!=None]
                for key,fn in (('lo',min),('hi',max),('median',statistics.median)):
                    out[name+'_'+key]=fn(x) if x else None
            totals.append(out)
        for base,new in (('P','A'),('A','D'),('D','T'),('P','T')):
            for i in range(1,n+1):
                a=lookup[i,base];b=lookup[i,new]
                e={'rate':rate,'base':base,'end':new,'rep':i,'base_index':a['index'],'end_index':b['index'],'both_complete':int(a['planned']==a['observed'] and b['planned']==b['observed'])}
                for k in ('window_tps','sent_tps','p99_ms','all_p99_ms'):
                    ok=a[k] is not None and b[k] is not None
                    e[k+'_delta']=b[k]-a[k] if ok else None
                    e[k+'_pct']=100*(b[k]/a[k]-1) if ok and a[k]!=0 else None
                paired.append(e)
    return totals,paired
def check_study(folder):
    plan=read(folder/'plan.json');suite=plan['suite'];verified=read(folder/'verified.json')
    need(verified['mode']==plan['mode']=='five-host-ssh' and plan['validators']==4 and plan['q']==3 and not plan['lab_profile'],'site scope')
    rows=records(folder/'records/runs.ndjson');starts=records(folder/'started.ndjson')
    count=dict(preflight=2,low=4,recovery=33,locks=6,long=48)[suite]
    need(len(rows)==len(starts)==len(plan['order'])==verified['cells']==count,'complete plan')
    need(len({r['file'] for r in rows})==count,'unique trials')
    results=[]; proof=[]; details=[];resources=[];messages=[]
    for i,(a,entry,planned) in enumerate(zip(rows,starts,plan['order'],strict=True),1):
        need(a['index']==i and a['status']=='ok' and all(a[k]==v for z in (entry,planned) for k,v in z.items()),'attempt order and identity')
        name=a['file']
        need(Path(name).name==name and not name.startswith('.'),'trace path')
        raw=encoded(folder/'records'/name,a['sha256'])
        need(digest(folder/'transport'/name)==a['trace'],'relay trace sha')
        if 'arm' in a:
            need(a['seconds']==(8 if suite=='low' else 24),'window duration')
            need(digest(folder/'records'/('input-'+str(a['rep'])+'.json.gz'))==a['fixture'],'matched fixture')
            results.append(single(a,raw))
            diag,resources1,issues=extra_timed(a,raw,encoded(folder/'transport'/name,a['trace']),folder)
            details.append(diag);resources.append(resources1);messages.extend(issues)
        else:results.append(recovery(a,raw))
        d=a['transport']
        need(d['proof_failed']==sum(d[k] for k in ['proof_caller_closed','proof_dial','proof_peer_dial','proof_timeout','proof_other']),'proof outcome partition')
        need(d['proof_ok']==d['paired']==d['signed'],'verified replies')
        proof.append(dict(index=i,which=a.get('case') or a.get('arm'),**{k:d[k] for k in ('proof_ok','proof_not_ready','proof_failed','proof_caller_closed','closed_peer_ready','proof_dial','proof_peer_dial','proof_timeout','proof_other','proof_max_us','rpc_failures')}))
    for k,j in [('proof_replies','proof_ok'),('proof_failures','proof_failed'),('rpc_failures','rpc_failures')]:
        need(verified[k]==sum(x[j] for x in proof),'verified total '+k)
    need(sum(x['commits'] if 'arm' in x else x['heights'] for x in results)==verified['verified_blocks'],'block inventory')
    return results,proof,details,resources,messages
def run(root,dest):
    dest.mkdir(exist_ok=False,parents=True)
    output={}
    for folder in sorted(root.iterdir()):
        if not folder.is_dir() or not (folder/'verified.json').is_file():continue
        suite=read(folder/'plan.json')['suite']
        need(suite not in output,'duplicate suite')
        rows,proof,details,resources,messages=check_study(folder)
        table(dest/(suite+'-attempts.csv'),rows);table(dest/(suite+'-proof.csv'),proof)
        output[suite]=len(rows)
        if 'arm' in rows[0]:
            compare_records(rows,proof,details)
            table(dest/(suite+'-delivery.csv'),details);table(dest/(suite+'-resources.csv'),resources)
            if messages:table(dest/(suite+'-exceptions.csv'),messages)
            totals,paired=summary_times(rows)
            table(dest/(suite+'-totals.csv'),totals);table(dest/(suite+'-pairs.csv'),paired)
    need(output,'missing results')
    print('Reconciled',output)
if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('independent.py results new-directory')
    run(Path(sys.argv[1]),Path(sys.argv[2]))

