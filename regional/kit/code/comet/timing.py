"""Count real visits to VerifyClaim with a separate instrumented app.
Python timing.py --bin <diag-bin> --out <new-folder> [--pilot]
This cohort does not replace the measurements made on the uninstrumented app.
"""
import argparse, json, os, re, tempfile, time, contextlib, statistics
from pathlib import Path
import compare as c
def collect(folder,rep,arm,rate,seconds,row):
    tip=row['common_tip']
    result=[]
    for i in range(4):
        text=(folder/f'app{i}.log').read_text(encoding='utf8',errors='replace')
        records=[json.loads(m) for m in re.findall(r'VERIFYCOUNTS (\{[^\n]+\})',text)]
        by_h={r['height']:r for r in records if r['height']<=tip}
        c.check(list(by_h)==list(range(1,tip+1)),'missing counters')
        r=by_h[tip];c.check(r['claims']==row['observed'],'common app count')
        c.check(r['calls'][3]>=row['observed'],'finalization count')
        c.check(not rate or sum(r['ns'])>0,'empty measurement')
        c.check(rate or sum(r['calls'])==0,'unexpected input')
        for h,a in by_h.items():
            x=dict(rep=rep,arm=arm,rate=rate,seconds=seconds,replica=i,tip=tip,height=h,accepted=a['claims'])
            for key in ['calls','ns','failures']:
                for k,name in enumerate(['mempool','prepare','proposal','finalize']):
                    x[key+'_'+name]=a[key][k]
                    if h>1:c.check(a[key][k]>=by_h[h-1][key][k],'counter rollback')
            result.append(x)
    return result
def run(args):
    c.B=args.bin.resolve()
    c.env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
    c.env['GOMAXPROCS']='2'
    out=args.out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    seconds=3 if args.pilot else 8
    rates=[0,8] if args.pilot else [0,8,32,64]
    arms='AD'
    for rep in range(1,2 if args.pilot else 4):
        with tempfile.TemporaryDirectory(prefix='counts_') as tmp:
            home=Path(tmp).resolve()
            c.check('onedrive' not in str(home).lower(),'temporary path')
            data,costs,addresses=c.fresh(home,seconds*max(rates))
            for j,rate in enumerate(rates):
                for arm in (arms if (j+rep)%2 else arms[::-1]):
                    children=[]
                    with tempfile.TemporaryDirectory(prefix='verify_',dir=home) as path:
                        folder=Path(path)
                        with contextlib.ExitStack() as stack:
                            try:
                                c.boot(home,arm,folder,children,stack)
                                row=c.measure(rep,arm,rate,seconds,data,addresses,out)
                                c.check(all(p.poll() is None for p in children),'child exit')
                            finally:c.finish(children)
                        records=collect(folder,rep,arm,rate,seconds,row)
                        c.csvout(out/f'{rep}_{arm}_{rate}_counts.csv',records)
                        tip=[x for x in records if x['tip']==x['height']]
                        totals={k:sum(x[k] for x in tip) for k in tip[0] if k.startswith(('calls_','ns_','failures_'))}
                        total_ns=sum(v for k,v in totals.items() if k.startswith('ns_'))
                        total_calls=sum(v for k,v in totals.items() if k.startswith('calls_'))
                        row.update(totals,mean_ms_per_replica=total_ns/4e6,
                                   calls_per_item_replica=total_calls/(4*row['observed']) if row['observed'] else None)
                        with (out/'summary.ndjson').open('a',encoding='utf8') as f:
                            f.write(json.dumps(row,separators=(',',':'))+'\n')
                        c.emit(rep=rep,arm=arm,rate=rate,observed=row['observed'],calls=total_calls,
                               mean_ms_per_replica=row['mean_ms_per_replica'])
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--bin',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--pilot',action='store_true')
    run(p.parse_args())
