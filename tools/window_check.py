"""Additional boundary diagnostic for the archived deployment, from the paired release.
Run from the project root with a copy of the archived ZIP, as for history.py.
The repeated load driver queries counts before heights. Never infer a per-block
trace from the ratio of two independently queried quantities.
"""
from pathlib import Path
import csv,json,zipfile,statistics,hashlib
root=Path(__file__).resolve().parents[1]
archive=Path("xuzhe-TDSC_260810_[expri]/release/reproducibility/Docket_Reproducibility_Package.zip")
def sha(b):return hashlib.sha256(b).hexdigest()
def need(t,s):
    if not t:raise ValueError(s)
need(sha(archive.read_bytes())=='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f','release')
rows=[]
with zipfile.ZipFile(archive) as z:
    hashes={k:h for h,k in (s.split(maxsplit=1) for s in z.read('experiments/manifests/REPRODUCIBILITY_MANIFEST.sha256').decode('utf-8-sig').splitlines() if s.strip())}
    def read(k):
        b=z.read(k);need(sha(b)==hashes[k],k)
        return b.decode('utf-8-sig')
    recipe=read('deploy/RUNBOOK.md')
    need('--max-block-work 20' in recipe and 'tdsc-multiregion-main-20260809' in recipe,'deployment recipe')
    runner=read('experiments/runners/run_openloop_loadgen.mjs')
    need('Math.max(...valid)' in runner and 'Math.min(...heights)' in runner,'max/min counting')
    for side in ('start','end'):
        need(runner.index('measure.'+side+'Count = await committedCount()')<
            runner.index('measure.'+side+'HeightSnapshot = await committedHeightSnapshot()'),'observation order')
    for k in z.namelist():
        if not (k.startswith('experiments/runs/rc7/openloop-repeated-01/cells/') and k.endswith('/OPENLOOP_RESULTS.ndjson')):continue
        r=json.loads(read(k))
        zc=r['committed_count_boundary'];zh=r['committed_height_boundary']
        c=zc['end']-zc['start'];a=zh['start']['minimum'];b=zh['end']['minimum']
        need(c==zc['delta'] and b>a,'endpoints')
        for s in ['start','end']:
            heights=[v['height'] for v in zh[s]['observations']]
            need(len(heights)==7 and min(heights)==zh[s]['minimum'] and max(heights)==zh[s]['maximum'],'height samples')
        rows.append(dict(target=r['lambda_target'],rep=r['replicate'],count_start=zc['start'],count_end=zc['end'],
            growth=c,start_min=a,start_max=zh['start']['maximum'],end_min=b,end_max=zh['end']['maximum'],
            height_change=b-a,ratio=c/(b-a),recipe_limit=20))
rows.sort(key=lambda t:(t['target'],t['rep']))
need(len(rows)==18 and sum(x['height_change'] for x in rows)==6261,'window coverage')
for rate in [10,25,50,100,200,400]:
    a=[x['ratio'] for x in rows if x['target']==rate]
    need(len(a)==3,'repetition count')
    print(rate,*(round(op(a),4) for op in (min,statistics.median,max)))
with (root/'evidence/tables/regional_limits.csv').open('w',encoding='utf-8-sig',newline='') as f:
    w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
