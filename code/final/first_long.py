"""Audit the first 24-second series, including failures and a possible
predefined stop after three failures. No imputation or cross-series pooling.
"""
from pathlib import Path
import argparse, json
from evaluate import need, un, run_metrics, sha, b64, emit, rng, csvblob
from bench import design
from postread import INPUT

ROOT=Path(__file__).resolve().parents[2]
def get(f):return json.loads(f.read_bytes())

def audit(folder,write):
    manifest=get(ROOT/'evidence/recovery3/freeze.json')
    built=get(ROOT/'evidence/recovery3/rebuilt.json')
    p=get(folder/'plan.json')
    logs=list(map(json.loads,(folder/'runs.ndjson').read_bytes().splitlines()))
    expected=design('long')
    need(p['design']=='long' and p['order']==expected and 'collector' not in p,'campaign')
    need(p['inputs']==INPUT and sha((Path(__file__).parent/'bench.py').read_bytes())==INPUT['benchmark']
         and sha((Path(__file__).parent/'sender.go').read_bytes())==INPUT['sender']
         and p['sender']==built['sender'] and manifest['files']['compare.py']==INPUT['base'],'driver')
    for k,d in p['binary'].items():
        tag,file=k.split('/')
        ref=manifest['build']['binaries'] if tag=='T' else manifest['comparators']
        need(ref[file+'.exe']==d,'executable')
    need((p['lanes'],p['drain'],p['commit_ms'],p['goproc'])==(32,25,100,2),'runtime')
    prefixes=[[v[k]for k in ('rep','rate','arm','seconds')]for v in logs]
    need(prefixes==expected[:len(logs)],'missing or reordered attempt')
    failed=[];used=set();fixtures={};chains=set();rows=[]
    for z in logs:
        need(len(failed)<3,'unexpected run after stop')
        rep,rate,a,w=[z[k]for k in ('rep','rate','arm','seconds')]
        k=f'{rep}-{rate}-{a}.json.gz'
        need(k==z['file'],'trace identity')
        if rep not in fixtures:
            f=f'input-{rep}.json.gz'
            fx=un(folder/f,z['fixture']);used.add(f)
            g=json.loads(b64(fx['genesis']));inputs=[b64(i)for i in fx['inputs']]
            need(g['chain_id']==fx['rules']['Chain'] and g['chain_id'] not in chains,'genesis')
            chains.add(g['chain_id'])
            need(len(set(inputs))==len(inputs)==24*512,'long fixture')
            fixtures[rep]=(z['fixture'],g,inputs)
        h,g,inputs=fixtures[rep];need(z['fixture']==h,'matching fixture')
        if z['status']=='failed':
            need(z.get('reason') and 'sha256' not in z,'failure record')
            failed.append([rep,rate,a,z['reason']])
            continue
        need(z['status']=='ok','unexpected status')
        row=un(folder/k,z['sha256']);used.add(k)
        s=run_metrics(row,inputs,g,rate,w,a)
        need(s==z['stats'],'timing record')
        rows.append(dict(rep=rep,rate=rate,arm=a,seconds=w,**s))
    need(len(logs)==len(expected) or len(failed)==3,'early stop')
    need(used=={f.name for f in folder.glob('*.json.gz')},'unlisted data')
    cells=[]
    for rate in [64,256,512]:
        for arm in 'PADT':
            records=[r for r in rows if (r['arm'],r['rate'])==(arm,rate)]
            attempts=sum(1 for v in logs if (v['arm'],v['rate'])==(arm,rate))
            cells.append(dict(rate=rate,arm=arm,attempts=attempts,complete=len(records),
                              observations=sum(v['by'] for v in records),
                              observed_s=rng([v['observed_s'] for v in records])))
    s=dict(planned=len(expected),attempts=len(logs),complete=len(rows),failed=failed,
           unstarted=len(expected)-len(logs),summaries=cells)
    emit(folder,'runs.csv',csvblob(rows),write)
    emit(folder,'tables.json',(json.dumps(s,indent=1)+'\n').encode(),write)
    print(json.dumps({k:v for k,v in s.items()if k!='summaries'}))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path)
    p.add_argument('--write',action='store_true')
    a=p.parse_args()
    audit(a.folder,a.write)
