"""Check fixed-window accounting and the length of follow-up, independently of host timing.
Python 3.11+, standard library only; reads the returned raw evidence and never starts a node."""
from pathlib import Path
from collections import Counter
import csv,gzip,hashlib,math,statistics,sys,io,json
root=Path(__file__).resolve().parent
def need(valid,why):
    if not valid:raise ValueError(why)
def read_rows(path):
    with path.open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def encode(rows):
    f=io.StringIO(newline='')
    writer=csv.DictWriter(f,fieldnames=tuple(rows[0]),lineterminator='\n')
    writer.writeheader();writer.writerows(rows)
    return f.getvalue().encode('utf-8-sig')
def recalculate(root):
    d,=list((root/'results').glob('long-*/records'))
    resources=read_rows(root/'recount/long-resources.csv')
    log=[json.loads(x) for x in (d/'runs.ndjson').read_bytes().splitlines()]
    need(len(log)==len(resources)==48,'stage count')
    bycell=[];pairs=[]
    for a,res in zip(log,resources,strict=True):
        key={k:a[k] for k in ('index','rep','rate','arm')}
        need(all(str(v)==res[k] for k,v in key.items()),'resource alignment')
        f=d/a['file'];need(f.parent==d and f.is_file() and not f.is_symlink(),'trace identity')
        with f.open('rb') as h:need(hashlib.file_digest(h,'sha256').hexdigest()==a['sha256'],'trace digest')
        with gzip.open(f) as h:run=json.load(h)
        planned=a['rate']*24;end=24000000
        need(a['seconds']==24 and run['DrainSeconds']==25 and len(run['Response'])==planned,'interval')
        sent={i for i,(t,v,c) in enumerate(run['Response']) if c==0 and 0<=t<end}
        missed={i for i,(t,v,c) in enumerate(run['Response']) if c==-3 and t==v==-1}
        need(len(sent)+len(missed)==planned,'all items accepted or not dispatched')
        stamps={i:b['Us'] for b in run['Blocks'] for i in (b['Users'] or [])}
        need(set(stamps)==sent and len(stamps)==sum(len(b['Users'] or []) for b in run['Blocks']),'unique observation for every dispatched item')
        last=max(stamps.values())
        need(last<=run['EndUs'] and last<=49000000,'last observation')
        cutoff=sum(t<end for t in stamps.values());more=len(stamps)-cutoff
        need(cutoff+more+len(missed)==planned,'partition')
        need(cutoff==a['stats']['by'] and more==a['stats']['after_window'] and len(missed)==a['stats']['unissued'],'native counts')
        if missed:need(run['EndUs']>=49000000,'observation loop ends before drain cutoff')
        post=[b for b in run['Blocks'] if b['Us']>last]
        need(all(not b['Users'] for b in post),'nonempty post-completion block')
        period=min(float(res['v'+str(i)+'_s']) for i in range(1,5))
        need(period>=(run['EndUs']/1e6)-.01,'resource clock envelope')
        r=dict(**key,planned=planned,unissued=len(missed),within_24s=cutoff,after_24s=more,last_user_s=last/1e6,wait_after_24s_ms=max(0,last-end)/1e3,observer_end_s=run['EndUs']/1e6,observer_after_final_user_s=(run['EndUs']-last)/1e6,blocks_after_last_user=len(post),min_validator_sample_s=period,max_validator_sample_s=max(float(res['v'+str(i)+'_s']) for i in range(1,5)),validator_write_MiB=res['all_val_write_MiB'],app_write_MiB=res['all_app_write_MiB'])
        bycell.append(r)
    for rate in (64,256,512):
        for ref in ('P','D'):
            for rep in (1,2,3,4,'sum'):
                def select(arm):
                    q=[z for z in bycell if z['rate']==rate and z['arm']==arm and (rep=='sum' or z['rep']==rep)]
                    need(len(q)==(4 if rep=='sum' else 1),'pair width')
                    return {k:sum(v[k] for v in q) for k in ('planned','unissued','within_24s','after_24s')}
                b=select(ref);t=select('T')
                gap=b['within_24s']-t['within_24s']
                difference=t['unissued']-b['unissued'];late=t['after_24s']-b['after_24s']
                need(t['planned']==b['planned'] and gap==difference+late,'gap identity')
                pairs.append(dict(rate=rate,rep=rep,reference=ref,ref_by=b['within_24s'],T_by=t['within_24s'],ref_minus_T_by=gap,T_minus_ref_unissued=difference,T_minus_ref_after_window=late))
    return bycell,pairs
def check(path,out=None):
    measurements,gaps=recalculate(path)
    for name,data in (('follow-up.csv',measurements),('window-gap.csv',gaps)):
        b=encode(data)
        if out is None:need((path/'analysis'/name).read_bytes()==b,'table disagreement '+name)
        else:
            out.mkdir(exist_ok=True,parents=True)
            with (out/name).open('xb') as fp:fp.write(b)
    missing=[x for x in measurements if x['unissued']]
    print('Checked 48 windows. Runs with unsent items:',len(missing),'; no-user blocks after final observation:',sum(x['blocks_after_last_user'] for x in missing))
    print('Latest user observation in seconds:',max(r['last_user_s'] for r in measurements))
    for g in gaps:
        if g['rep']=='sum' and g['rate']==512:print(g)
if __name__=='__main__':check(root)
