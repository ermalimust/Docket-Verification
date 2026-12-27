"""Check the public regional bundle with Python 3.11 or later.
Use --cache PATH for additional native replay. This program does not contact hosts.
"""
import argparse, csv, hashlib, io, json, re, statistics, subprocess as sp, sys, tempfile
from pathlib import Path
HERE=Path(__file__).resolve().parent
def need(x,msg):
    if not x:raise ValueError(msg)
def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def hashes():
    seen=set()
    for record in (HERE/'SHA256SUMS').read_text('utf-8').splitlines():
        sha,rel=record.split('  ',1)
        x=HERE/rel
        need(re.fullmatch('[a-f0-9]{64}',sha) and x.resolve().is_relative_to(HERE) and
             x.is_file() and not x.is_symlink() and x.relative_to(HERE).as_posix()==rel and
             rel not in seen, 'unexpected digest entry')
        need(digest(x)==sha,'digest mismatch '+rel)
        seen.add(rel)
    for folder in ('results','reports','recount','kit','audit','analysis'):
        for f in (HERE/folder).rglob('*'):
            need(not f.is_symlink(),'symlink '+f.name)
            if f.is_file() and '__pycache__' not in f.parts:
                need(f.relative_to(HERE).as_posix() in seen,'unlisted file '+f.name)
    pin=json.loads((HERE/'kit/PIN.json').read_bytes())
    need(len(pin['files'])==65 and len([s for s in seen if s.startswith('results/')])==228,'inventory')
    for f,h in pin['files'].items():
        need(digest(HERE/'kit'/f)==h,'source pin '+f)
    for _,d in paths():
        for f,h in json.loads((d/'plan.json').read_bytes())['drivers'].items():
            need(digest(HERE/'kit'/f)==h,'capture driver '+f)
    print(f'OK {len(seen)} files, 65 pinned base files and all capture drivers.',flush=True)
def paths():
    expected={'preflight':2,'low':4,'recovery':33,'locks':6,'long':48}
    obj={}
    for d in (HERE/'results').iterdir():
        if not d.is_dir():continue
        p=json.loads((d/'plan.json').read_bytes());k=p['suite']
        need(k in expected and k not in obj and len(p['order'])==expected[k] and p['mode']=='five-host-ssh','suite inventory')
        obj[k]=d
    need(obj.keys()==expected.keys(),'missing suite')
    return [(k,obj[k]) for k in expected]
def perform(*args):
    sp.run([sys.executable,'-B','-X','utf8',*map(str,args)],cwd=HERE,stdin=sp.DEVNULL,check=True)
def readcsv(f):
    with f.open(encoding='utf-8-sig',newline='') as fd:return list(csv.DictReader(fd))
def measures(tmp):
    perform(HERE/'independent.py',HERE/'results',tmp/'recount')
    folder=HERE/'recount'
    need({f.name for f in folder.glob('*.csv')}=={f.name for f in (tmp/'recount').glob('*.csv')},'CSV coverage')
    for f in folder.glob('*.csv'):
        need(f.read_bytes()==(tmp/'recount'/f.name).read_bytes(),'count mismatch '+f.name)
    counts={}
    for k in ('low','long'):
        tx=readcsv(folder/(k+'-totals.csv'))
        by_arm={(int(row['rate']),row['arm']):row for row in tx}
        official=json.loads((HERE/'reports'/k/'summary.json').read_bytes())
        need(len(official['loads'])==len(by_arm),'groups')
        for a in official['loads']:
            row=by_arm[a['rate'],a['arm']]
            for key in 'complete planned sent unissued by after_window observed unknown rejected unknown_seen ok_missing queries_failed late_rounds'.split():
                need(int(row[key])==a[key],key+' totals')
            for tag,source in [('window_tps_median','observed_s_median'),('sent_tps_median','dispatch_s_median'),('p99_ms_median','p99_ms_median'),('all_p99_ms_median','all_p99_ms_median')]:
                if a[source] is not None:need(abs(float(row[tag])-a[source])<0.000002,source)
                else:need(not row[tag],'medians with missing observations')
        for a,b in zip(official['dispatch'],readcsv(folder/(k+'-delivery.csv')),strict=True):
            for src,tag in [('index','index'),('unissued_after_late_reply','unsent_after_late_reply'),('unissued_after_early_reply','unsent_after_early_reply'),('unissued_without_prior','unsent_without_predecessor')]:
                need(a[src]==int(b[tag]),'dispatch assignment')
        counts[k]={tag:sum(int(a[tag]) for a in tx) for tag in ('planned','sent','unissued','by','after_window','observed','rejected','unknown','ok_missing')}
    need(json.loads((HERE/'audit/independent.json').read_bytes())==counts,'independent totals')
    print('OK independent counts, coverage, four-arm totals and per-lane exceptions.',flush=True)
    print(counts,flush=True)
def link_audit():
    data=json.loads((HERE/'audit/links.json').read_bytes())
    need(re.fullmatch('[a-f0-9]{64}', data['program']), 'original link check identifier')
    refs=readcsv(HERE/'audit/links.csv');roles=['v1','v2','v3','v4','loadgen']
    intervals=[]
    need(len(refs)==16 and set(data['results'])==set(roles),'all directions')
    for i,r in enumerate(roles):
        x=data['results'][r]
        need(x['src']==i and x['received']==([j for j in range(5) if i!=j] if i<4 else []),'source')
        need([a['dst'] for a in x['outgoing']]==[j for j in range(4) if i!=j],'targets')
        for a in x['outgoing']:
            z=refs[len(intervals)];times=a['echo_us']
            need(z['source']==r and z['destination']==roles[a['dst']] and len(times)==16 and min(times)>0 and a['bytes']==4194304,'path membership')
            need(float(z['median_ms'])==statistics.median(times)/1000 and float(z['bulk_Mbps'])==round(8*a['bytes']/a['bulk_us'],4) and int(z['tcp_total_retrans'])==int(a['tcp_total_retrans']),'path check')
            intervals.append((a['begin'],a['ended']))
    need(len(intervals)==16 and all(x[1]<y[0] for x,y in zip(intervals,intervals[1:])),'measurements overlap')
    print('OK 16 directed paths, 256 warm echoes and 16 deliveries.',flush=True)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--cache',type=Path,help='cache created with kit/wan/build.py')
    a=p.parse_args()
    need(sys.version_info>=(3,11),'Python 3.11+')
    hashes()
    link_audit()
    with tempfile.TemporaryDirectory(prefix='regional-count-') as scratch:
        measures(Path(scratch).resolve())
    perform(HERE/'followup.py')
    perform(HERE/'paper_tables.py')
    from plot import csv_bytes, records
    need(csv_bytes(records()) == (HERE/'analysis/figure.csv').read_bytes(), 'regional figure source')
    print('OK exact figure data for all 48 timed runs.', flush=True)
    if a.cache:
        for name,path in paths():
            print('Replaying',name,flush=True)
            perform(HERE/'kit/wan/report.py','--cache',a.cache.resolve(),'--compare',path,HERE/'reports'/name)
        hashes()
        print('OK native replay and exact report comparison for 93 runs in 5 suites.',flush=True)
if __name__=='__main__':main()
