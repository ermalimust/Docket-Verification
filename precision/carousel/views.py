"""Describe local Carousel choices and the recorded omissions, one row per round."""
from pathlib import Path
from collections import Counter, defaultdict
from argparse import ArgumentParser
import json, base64
from report import HERE, load, ensure, csvtext, sha

def classify(folder):
    receipt = [json.loads(x) for x in (folder/'runs.ndjson').read_bytes().splitlines()]
    c, = [x for x in receipt if x['cell']['arm']=='C']
    f = folder/c['file']
    ensure(sha(f)==c['sha256'], 'raw capture')
    g = load(folder/'input-1.json.gz')
    genesis = json.loads(base64.b64decode(g['Genesis']))
    ids = [x['address'] for x in genesis['validators']]
    rank = [sorted(ids).index(x) for x in ids]
    raw = load(f)
    events = raw['meta']['events']
    views = raw['meta']['views']
    ensure(len(events)==len(views)==len(ids)==7, 'seven members')
    where = defaultdict(dict)
    omitted = Counter()
    for j, (entries, voter) in enumerate(zip(views, events)):
        for e in entries:
            h,r=e['h'],e['r']
            if 21<=h<=40:
                ensure(rank[j] not in where[h,r], 'repeat selector record')
                where[h,r][rank[j]]=e
        for e in voter:
            if e['event']=='silent':
                h,r=e['h'],e['r']
                ensure(21<=h<=40 and rank[j]<2 and
                       where[h,r][rank[j]]['leader']==rank[j], 'not a silent local proposer')
                omitted[h,r]+=1
    out=[]
    for h in range(21,41):
        b=raw['Blocks'][h-1]
        ensure(b['Height']==h, 'height')
        for r in range(b['Round']+1):
            seen=where[h,r]
            ls={x['leader'] for x in seen.values()}
            parents={tuple(x['endorsers'] or []) for x in seen.values()}
            mode='endorser' if r==0 else 'fallback'
            ensure(len(ls)>0, 'no choices')
            ensure(all(x['mode']==('endorsers' if r==0 else 'rr') for x in seen.values()),'fallback')
            ensure(len(ls)==1 or (r==0 and len(parents)>1), 'split with one parent signer set')
            nsel=sum(x['leader']==i for i,x in seen.items())
            eligible=sum(bool({0,1}&set(x['pool'])) for x in seen.values())
            out.append(dict(group=folder.name,offer=c['cell']['rate'],height=h,consensus_round=r,
                     mode=mode,decides=int(r==b['Round']),replicas=len(seen),
                     parent_sets=len(parents) if r==0 else '',distinct_leaders=len(ls),
                     replicas_with_a_silent_candidate=eligible,own_leader=nsel,
                     own_silent_leader=sum(x['leader']==i and i<2 for i,x in seen.items()),
                     unanimous_silent=int(len(seen)==7 and len(ls)==1 and min(ls)<2),
                     omissions=omitted[h,r]))
    ensure(len(where)==len(out) and sum(omitted.values())==sum(x['omissions'] for x in out),'round coverage')
    return out

def generate(root=HERE):
    rows=[]
    for gr in load(root/'evidence.json'):
        rr=classify(root/'data'/gr['group'])
        c,=[t for t in gr['rows'] if t['arm']=='C']
        d=c['trace']
        ensure(sum(1-x['decides'] for x in rr)==c['extra_rounds'], 'rounds')
        ensure(sum(x['omissions'] for x in rr)==d['observed_drops'], 'omissions')
        ensure(sum(x['distinct_leaders']>1 for x in rr)==d['period_divergent'], 'splits')
        ensure(sum(not x['decides'] and x['distinct_leaders']>1 and not x['omissions'] for x in rr)==d['lost_split_without_omission'], 'split only')
        rows.extend(rr)
    return rows

def main():
    ap=ArgumentParser()
    ap.add_argument('--out',type=Path)
    opts=ap.parse_args()
    rows=generate()
    body=csvtext(rows)
    fn='choices.csv'
    ensure((HERE/'results'/fn).read_text('utf8')==body,fn)
    if opts.out is not None:
        opts.out.mkdir(parents=True,exist_ok=True)
        (opts.out/fn).write_text(body,'utf8',newline='\n')
    for rate in (128,512):
        for mode in ('endorser','fallback'):
            a=[v for v in rows if v['offer']==rate and v['mode']==mode]
            print(rate,mode,'rounds',len(a),'splits',sum(v['distinct_leaders']>1 for v in a),
                  'withheld proposals',sum(v['omissions'] for v in a),
                  'unanimous silent choices',sum(v['unanimous_silent'] for v in a))
if __name__=='__main__':
    main()

