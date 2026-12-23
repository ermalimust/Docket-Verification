"""Read only the pinned archive and rebuild the historical rate and regional tables.
Use --all-events to repeat the full seven-node, 18-run event consistency check.
"""
from pathlib import Path
import argparse, zipfile, json, csv, statistics, hashlib, io, math
from collections import defaultdict
root=Path(__file__).resolve().parents[1]
out=root/'evidence/tables'
out.mkdir(exist_ok=True,parents=True)
def verify(v,description):
    if not v:raise RuntimeError(description)
def sha(x):return hashlib.sha256(x).hexdigest()
def write(name,rows):
    with (out/name).open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=rows[0].keys())
        w.writeheader();w.writerows(rows)
def all_nodes(base,lo,hi):
    series=[]
    for i in range(1,8):
        events=read(base+f'/nodes/v{i}/events.ndjson')
        rows=[]
        for row in events.splitlines():
            if b'COMMITTED' not in row:continue
            r=json.loads(row)
            if r['type']=='COMMITTED':
                rows.append((int(r['height']),int(r['round']),r['proposer'],r['proposal_digest'],r['state_root']))
        verify([row[0] for row in rows]==list(range(1,len(rows)+1)),'nonconsecutive history')
        series.append(rows)
    counts=list(map(len,series));common=min(counts)
    verify(0<=lo<hi<=common,'common height')
    for h in range(max(counts)):
        choices=set(r[h] for r in series if h<len(r))
        verify(len(choices)==1,'event disagreement')
        if lo<=h<hi:verify(next(iter(choices))[1]==0,'unexpected round')
    return dict(total_events=sum(counts),common_heights=common,measurement=hi-lo,partial_events=sum(counts)-7*common)
def emit_events():
    stats=[];groups=defaultdict(list)
    analysis='openloop-repeated-analysis-01/'
    raw=list(csv.DictReader(io.StringIO(read(analysis+'OPENLOOP_REPEATED_CELLS.csv').decode('utf-8-sig'))))
    resource={r['cell_id']:r for r in csv.DictReader(io.StringIO(read(analysis+'OPENLOOP_TELEMETRY_CELLS.csv').decode('utf-8-sig')))}
    verify(len(raw)==len(resource)==18,'regional cells')
    for cell in sorted(raw,key=lambda r:(int(r['target_rate']),int(r['replicate']))):
        name=cell['cell_id']
        base='openloop-repeated-01/cells/'+name
        item=json.loads(read(base+'/OPENLOOP_RESULTS.ndjson'))
        met=item['latency_ms'];issued=met['tracers_started'];done=met['samples']
        u=item['injected_total_including_warmup'];v=item['injected']
        params=item['parameters']
        every=params['tracer_every_admissions']
        slots=u//every-(u-v)//every
        verify(slots>=issued>=done and params['maximum_active_tracers']==32 and every==25,'coverage')
        verify(int(cell['latency_samples'])==done and int(cell['latency_incomplete'])==issued-done,'tracer counts')
        verify(math.isclose(float(cell['actual_injected_rate']),item['injected_rate']) and
               math.isclose(float(cell['goodput_committed_per_s']),item['committed_count_boundary']['delta']/float(cell['measured_span_seconds'])),'window')
        for label in ['p50','p95','p99']:
            v=cell['latency_'+label+'_ms']
            verify((int(v) if v else None)==met[label],'tracer percentile '+label)
        r=resource[name]
        cell.update(slots=slots,launched=issued,completed=done,cpu_pct=r['validator_cpu_mean_pct'],
                    egress_pct=r['validator_egress_peak_cap_pct'])
        if opt.all_events:
            heights=item['committed_height_boundary']
            counts=all_nodes(base,heights['start']['minimum'],heights['end']['minimum'])
            stats.append(dict(rate=cell['target_rate'],rep=cell['replicate'],**counts))
        groups[int(cell['target_rate'])].append(cell)
    write('regional.csv',[r for k in sorted(groups) for r in groups[k]])
    if opt.all_events:
        write('regional_check.csv',stats)
        totals={k:sum(x[k] for x in stats) for k in ('total_events','common_heights','measurement','partial_events')}
        verify(list(totals.values())==[95856,10834,6261,20018],'recheck evidence count')
        print(totals)
    for rate,group in sorted(groups.items()):
        print(rate,[sum(v[k] for v in group) for k in ['slots','launched','completed']])
def sustained():
    rows=[]
    for c in ['tail','curve','deeptail']:
        cases=[json.loads(v) for v in read('sustained-'+c+'-01/RESULTS.ndjson').splitlines() if v.strip()]
        verify(len(cases)==(60 if c=='tail' else 18),'case count')
        for i in cases:
            n=i['final_height']-i['warmup_heights'];batch=i.get('batch',0);t=i['throughput']
            span=t['steady_span_ms']
            verify(t['consumed_nullifiers']==batch*i['final_height'],'incomplete batch')
            verify(math.isclose(t['blocks_per_s'],1000*(n-1)/span),'blocks per second')
            rows.append(dict(case=i['case_id'],campaign=c,n=i['n'],network=i['network'],strategy=i['strategy'],batch=batch,
                planned_heights=n,timers=i['measured_heights'],intervals=n-1,
                p50=i['latency_ms']['p50'],p99=i['latency_ms']['p99'],p999=i['latency_ms']['p999'],
                span_ms=span,blocks_s=t['blocks_per_s'],published=t['work_admissions_per_s'],
                corrected=1000*batch*(n-1)/span))
    write('archived_sustained.csv',rows)
    for beta in [1,2,4,8,16,32]:
        data=[r for r in rows if r['batch']==beta]
        print(beta,statistics.median(d['corrected'] for d in data))
    cs=list(csv.DictReader(io.StringIO(read('censorship-01/censorship_study.csv').decode('utf-8-sig'))))
    write('weights.csv',[dict(family=r['label'].split('_')[0],cap=r['cap'],k=r['attackers'],credit=r['epoch_work'],
        predicted=r['predicted_share'],observed=r['observed_share'],run=r['longest_run_heights']) for r in cs])
    net=json.loads(read('censorship-network-01/result.json'))
    write('delay.csv',[dict(kind='observed',**net['inclusion_delay_heights'])])
    for origin,outname in [('network-longrun-01/ALLOCATION','network_counts'),('allocation-study-01/PROFILE_SUMMARY','profile'),
                           ('policy-comparison-01/ALLOCATION','heuristic'),('policy-comparison-01/ACCOUNTING','watermark')]:
        rows=list(csv.DictReader(io.StringIO(read(origin+'.csv').decode('utf-8-sig'))))
        write(outname+'.csv',rows)
    stream=[json.loads(b) for b in read('network-longrun-01/run/v1/events.ndjson').splitlines() if b'COMMITTED' in b]
    run=[{'height':int(e['height']),'winner':e['proposer'],'round':int(e['round'])} for e in stream if e['type']=='COMMITTED']
    verify(len(run)==10000 and run[0]['winner']=='v4' and all(x['round']==0 and x['height']==i for i,x in enumerate(run,1)),'long run')
    verify([sum(e['winner']==a for e in run[1:]) for a in ['v1','v2','v3','v4']]==[7499,834,833,833],'activation counts')
    verify(all(run[t]['winner']==run[t+12]['winner'] for t in range(1,len(run)-12)),'periodic from h2')
    write('longrun.csv',run)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--all-events',action='store_true')
    p.add_argument('--archive',type=Path,default=Path('xuzhe-TDSC_260810_[expri]/release/reproducibility/Docket_Reproducibility_Package.zip'))
    opt=p.parse_args()
    verify(sha(opt.archive.read_bytes())=='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f','archive')
    with zipfile.ZipFile(opt.archive) as z:
        man={n:h for h,n in (line.split(maxsplit=1) for line in z.read('experiments/manifests/REPRODUCIBILITY_MANIFEST.sha256').decode('utf-8-sig').splitlines() if line.strip())}
        def read(s):
            name='experiments/runs/rc7/'+s
            b=z.read(name);verify(sha(b)==man[name].lower(),name);return b
        sustained()
        emit_events()
