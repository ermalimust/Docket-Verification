"""Cross-check intervention records, timing, witness diagnostics and recovery."""
import argparse,sys,io,collections,json,hashlib,statistics as st,itertools as it,csv,gzip
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'code'))
import replay16
from check_results import need,lines,ev,table
import check_pairs as pair
def intervention():
    obs=json.loads((ev/'shift/intervention.json').read_text())
    need(obs['trace']==replay16.audit(ev/'matrix'),'measured author sequence')
    need(len(obs['repetitions'])==3==len({r['genesis'] for r in obs['repetitions']}),'repetitions or keys')
    output=[]
    for rep,r in enumerate(obs['repetitions'],1):
        model=r['model']
        need(model['different']==model['authors']==5035 and model['explained']==model['limit']==5050,'model result')
        need(len({a['authorization'] for a in r['records']})==1,'four arms share a configuration')
        group={a['tag']:a for a in r['records']}
        need(list(group)==r['ordering'].split(',') and set(group)=={'old0','new0','new1','old1'},'intervention design')
        for arm,e in group.items():
            blocks=e['blocks'];a=e['audit']
            need(len(blocks)==64 and a['received']==1024 and (arm.startswith('old') or a['readbacks']==1024),'coverage')
            order='\n'.join('|'.join([k,str(j),d,t]) for k,j,t,d in blocks)
            need(hashlib.sha256(order.encode()).hexdigest()==a['trace'],'commit fingerprints')
            need(a['images']==1 and not a['overdue'] and not a['sticky'],'persistence')
            need([i for i,b in enumerate(blocks,1) if b[1]]==([16] if arm.endswith('1') else []),'event sequence')
        seq=[v[0] for v in group['old0']['blocks'][:16]]
        need(len(set(seq))==16,'permutation')
        for mode in [0,1]:
            a,b=[group[which+str(mode)]['blocks'] for which in ('old','new')]
            need([e[:3] for e in a]==[e[:3] for e in b],'storage changed transition')
            need(all(e[0]==seq[(i+int(mode and i>=15))%16] and e[1]==int(mode and i==15) for i,e in enumerate(a)),'opportunity sequence')
            detail=[i+1 for i,(x,y) in enumerate(zip(a,b)) if x[3]!=y[3]]
            need(not detail or (mode==1 and detail==[16]),'unexpected digest differences')
            output.append(dict(rep=rep,timeout=mode,heights=len(a),matching_authors=len(a),matching_roots=len(a),
                different_proposal_digests=len(detail),author_16=a[15][0],root_16=a[15][2],root_64=a[-1][2]))
        for version in ['old','new']:
            a,b=[group[version+mode]['blocks'] for mode in ('0','1')]
            need(all((x[:3]==y[:3])==(i<15) and (x[2]==y[2])==(i<15) for i,(x,y) in enumerate(zip(a,b))),'timeout')
    table('intervention.csv',output)
    return dict(common_height_comparisons=sum(s['heights'] for s in output),root_differences_within_condition=0,
                changed_heights_per_version_with_timeout=49,uninterrupted_choice_16=obs['trace']['cycle'][-1],
                simulated_long=3,measured_author_checks=10100)
def startup():
    tests=[r for r in lines('startup.ndjson') if r['case']=='startup']
    arms=['image','journal','rebuild']
    design=set(it.product([100,1190,2000],range(1,7),arms))
    groups=collections.defaultdict(list)
    for t in tests:
        h=t['height'];op=t['arm'];rep=t['rep']
        design.remove((h,rep,op))
        need(t['files_identical']==4 and 0<t['ready_ns']<=t['ns'] and t['observations_per_node']==h and round(t['ns']/1e6,3)==t['ms']>0,'startup result')
        need((op=='image')==(t['mean_journal_bytes']==0),'startup arm')
        groups[h,op].append(t)
    need(not design,'missing startup runs')
    out=[]
    for h in [100,1190,2000]:
        cases=[t for t in tests if t['height']==h]
        need(len({(t['root'],t['next'],t['image_bytes']) for t in cases})==1,'restored state')
        if h!=100:need(cases[0]['next']==('v4' if h==1190 else 'v1'),'restored author')
        for op in arms:
            rows=groups[h,op]
            need(collections.Counter(t['position'] for t in rows)=={1:2,2:2,3:2},'order')
            vals=[t['ms'] for t in rows]
            out.append(dict(height=h,arm=op,runs=len(rows),median_ms=st.median(vals),min_ms=min(vals),max_ms=max(vals),
                            next_author=rows[0]['next'],image_bytes=rows[0]['image_bytes'],log_bytes=rows[0]['mean_journal_bytes']))
    table('startup.csv',out)
    return dict(starts=len(tests),all_ready=True)
def diagnostic(sub):
    d=ev/sub;rows=lines(sub+'/pairs.ndjson');p=json.loads((d/'plan.json').read_text())
    plan=p if sub=='quorums' else p['jobs']
    need([r['job'] for r in rows]==plan,'design')
    total=collections.Counter()
    with gzip.open(d/'traces.csv.gz','rb') as f:
        for r in rows:
            traces={}
            for e in r['rows']:
                arm=e['audit']['arm'];tw=pair.trace(f,e);traces[arm]=tw
                total[arm+'_heights']+=len(tw)
                if sub=='quorums':
                    q=e['audit']['certView'];w=q['proof'][0]['signers']
                    need(len(set(w))==len(w)==e['q'] and w==sorted(w),'witness set')
                    need(tw[1]['round']=='1' and [tw[1][k] for k in ('proposer','state_root','proposal_digest')]==[q[k] for k in ('author','root','digest')],'witness-to-trace')
            a,b=traces['old'],traces['new']
            need(len(a)==len(b) and all(all(x[k]==y[k] for k in ('round','proposer','state_root','items')) for x,y in zip(a,b)),'matched controls')
            for i,(x,y) in enumerate(zip(a,b)):
                need((x['proposal_digest']!=y['proposal_digest'])==(sub=='quorums' and i==1 and not r['match']),'digest comparison')
            total['different']+=not r['match']
        need(f.read(1)==b'','extra control records')
    return dict(total)
def phases():
    logs=lines('phases/summary.ndjson')
    design=set(it.product([1,2,3,4],['old','new']))
    names=['intent_ns','journal_ns','fsync_inside_journal_ns','image_ns','replace_ns','check_ns','metrics_ns','storage_ns']
    output=[]
    need(len({r['root'] for r in logs})==1,'storage measurements terminal agreement')
    for r in logs:
        rep=r['rep'];arm=r['arm']
        design.remove((rep,arm))
        need(r['position']==(1 if (arm=='old')==(rep%2==1) else 2),'order')
        raw=gzip.decompress((ev/f'phases/{rep}_{arm}.csv.gz').read_bytes())
        need(hashlib.sha256(raw).hexdigest()==r['sha256'],'phases checksum')
        values=collections.defaultdict(list)
        for i,row in enumerate(csv.DictReader(io.StringIO(raw.decode()))):
            need(int(row['h'])==i%2000+1 and row['replica']=='v'+str(1+i//2000),'phase coverage')
            z=[int(row[k]) for k in names]
            need(z[1]>=z[2] and z[-1]==sum(z[:2])+sum(z[3:6]),'component sum')
            need((z[0]==z[1]==z[2]==z[5]==0)==(arm=='old'),'phase type')
            for k,v in zip(names,z):values[k].append(v)
        x=values['storage_ns']
        need(len(x)==r['observations']==8000 and st.median(x)==r['median_ns'] and st.mean(x)==r['ns_per_op'],'timings')
        summary=dict(rep=rep,arm=arm,observations=len(x))
        for k,v in values.items():
            summary[k[:-3]+'_mean_us']=st.mean(v)/1000
            summary[k[:-3]+'_median_us']=st.median(v)/1000
            summary[k[:-3]+'_p99_us']=sorted(v)[7919]/1000
        output.append(summary)
    need(not design,'missing phase cells')
    table('storage_phases.csv',output)
    return {arm:{k:st.median(v[k] for v in output if v['arm']==arm) for k in output[0] if k.endswith('_mean_us') or k=='storage_p99_us'} for arm in ['old','new']}
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--only',nargs='+',choices=['shift','startup','delivery','quorums','phases'])
    data=parser.parse_args()
    stats={}
    for key in data.only or ['shift','startup','delivery','quorums','phases']:
        stats[key]=intervention() if key=='shift' else startup() if key=='startup' else phases() if key=="phases" else diagnostic(key)
    if not data.only:(ev/'tables/additional_checks.json').write_text(json.dumps(stats,indent=2)+'\n')
    print(json.dumps(stats))
