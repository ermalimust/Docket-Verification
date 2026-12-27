"""Repeat the entire 24-second study with fresh keys and post-window reads.
The validators, applications, sender, workload, order and clock are those of
bench.py. The collector is invoked only after the sender process has exited.
No measured request or poll is retried. This module is independent of T.
"""
from pathlib import Path
import sys, argparse, time, json, gzip, http.client
import bench
from bench import check, enc, sha, digest, log, read

HERE = Path(__file__).resolve().parent
IDLE = 2
METHODS = {'status', 'blockchain', 'block', 'block_results', 'commit', 'validators'}
SENDER = ('First','Response','Blocks','PollErrors','EndUs','Digest','Lanes','DrainSeconds')
BLOCK = ('Height','Us','Hash','Author','Users','Path','Marker')
INPUT = {'benchmark':'08155c0c30c12e36f018bc9b0a167f2066d80cc8ab995a5e51b300d912575507',
         'sender':'62fc9a4be2c89f664d8a3e83aed9b2aac1d4fe4afc7f9d796d7328a8c8a5b626',
         'base':'2deef82c69044f88eaabb77f360bf330048993196d888152ca4721e2da7dccd7'}

def settings():
    return dict(post_read_source=sha(Path(__file__)),idle_limit_s=IDLE,
                read_retries=1,methods=sorted(METHODS))

def snapshot(row):
    # Retain the entire original record emitted by the completed Go sender.
    raw={k:row[k] for k in SENDER}
    raw['Blocks']=[{k:b[k] for k in BLOCK} for b in row['Blocks']]
    return digest(enc(raw))

def run(args):
    args.which='long'
    prior=bench.plan
    collect=bench.observed
    def plan(*a):
        p=prior(*a)
        check(p['inputs']==INPUT,'different sender or study driver')
        return dict(p,collector=settings())
    class Reader(bench.Request):
        def __init__(self,i=0):
            super().__init__(i)
            self.peer=i
            self.last=None
        def fetch(self,method,params=None):
            check(method in METHODS,'only post-window reads are permitted')
            stats['calls']+=1
            gap=0 if self.last is None else time.monotonic()-self.last
            if gap>=IDLE:
                self.close()
                stats['renewed'][self.peer]+=1
                stats['gaps_ms'].append([self.peer,method,int(1000*gap)])
            try:
                out=super().fetch(method,params)
            except (OSError,http.client.HTTPException) as err:
                self.close()
                stats['retried'].append([self.peer,method,type(err).__name__])
                out=super().fetch(method,params)
            self.last=time.monotonic()
            return out
    stats={}
    def after(row,arm,inputs,g,folder):
        check(set(row)==set(SENDER) and all(set(z)==set(BLOCK) for z in row['Blocks']),'unexpected timing field')
        stats.clear()
        stats.update(chain=g['chain_id'],arm=arm,planned=len(row['Response']),sender_record=snapshot(row),
                     calls=0,renewed=[0]*4,retried=[],gaps_ms=[],complete=False)
        try:
            collect(row,arm,inputs,g,folder)
            check(snapshot(row)==stats['sender_record'],'post-window read changed observation')
            stats['complete']=True
        finally:
            log(args.output/'collection.ndjson',stats)
    # bench.Request is local to observed(). The setup module's Request
    # and the separate sender executable used during timing are unchanged.
    bench.plan=plan
    bench.Request=Reader
    bench.observed=after
    bench.main(args)

def audit(folder):
    pl=read(folder/'plan.json')
    check(pl['collector']==settings() and pl['inputs']==INPUT and pl['design']=='long','collector identity')
    logs=list(map(json.loads,(folder/'runs.ndjson').read_bytes().splitlines()))
    checks=list(map(json.loads,(folder/'collection.ndjson').read_bytes().splitlines()))
    check(len(logs)==len(checks)==len(bench.design('long')),'collector record count')
    chains={}
    for e,r in zip(logs,checks):
        j=e['rep']
        if j not in chains:
            f=folder/f'input-{j}.json.gz'
            chains[j]=json.loads(bench.b64(json.loads(gzip.decompress(f.read_bytes()))['genesis']))['chain_id']
        check((r['chain'],r['arm'],r['planned'])==(chains[j],e['arm'],e['seconds']*e['rate']),'read scope')
        check(len(r['renewed'])==4 and 0<=sum(r['renewed'])<=r['calls'],'idle record')
        check(all(0<=i<4 and fn in METHODS for i,fn,_ in r['retried']),'read type')
        check([sum(i==t for i,_,_ in r['gaps_ms']) for t in range(4)]==r['renewed'],'read counts')
        check(all(0<=i<4 and fn in METHODS and ms>=1000*IDLE for i,fn,ms in r['gaps_ms']),'idle interval')
        if e['status']=='ok':
            row=json.loads(gzip.decompress((folder/e['file']).read_bytes()))
            check(r['complete'] and r['sender_record']==snapshot(row),'timing record')
            check(r['calls']>=4+3*len(row['Blocks'])+16,'missing peer reads')
    print(json.dumps(dict(records=len(checks),complete=sum(t['complete']for t in checks),
             idle_reconnections=sum(sum(t['renewed'])for t in checks),
             gaps_at_least_10s=sum(ms>=10000 for t in checks for i,fn,ms in t['gaps_ms']),
             post_window_read_retries=sum(len(t['retried'])for t in checks))))

if __name__=='__main__':
    p=argparse.ArgumentParser()
    commands=p.add_subparsers(dest='operation',required=True)
    create=commands.add_parser('run')
    for k in ['base','test','sender','freeze','output']:create.add_argument(k,type=Path)
    commands.add_parser('audit').add_argument('folder',type=Path)
    a=p.parse_args()
    if a.operation=='run':run(a)
    else:audit(a.folder)
