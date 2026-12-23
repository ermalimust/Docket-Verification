"""Recompute local P/A/D/T run summaries from per-offer and per-block ledgers.
Tip records are observed RPC responses, not additional cryptographic witnesses.
"""
from pathlib import Path
from statistics import median
import argparse,base64,csv,hashlib,json,math,re,io

def check(ok,why):
    if not ok:raise ValueError(why)
def quantile(v,p):
    return sorted(v)[math.ceil(p*len(v))-1] if v else None
def hexd(s):
    return re.fullmatch('[a-fA-F0-9]{64}',s or '') is not None
def csvread(f):
    with f.open(encoding='utf-8',newline='') as src:return list(csv.DictReader(src))
def summary(folder):
    plan=json.loads((folder/'plan.json').read_bytes())
    arms=plan['arms'];n=plan['repetitions'];rates=plan['rates'];sec=plan['seconds']
    check(arms==list('PADT') and (n,rates,sec) in [(4,[0,8,32,64],8),(1,[8],3)],'unrecognized design')
    check(plan['driver_sha256']==hashlib.sha256(Path(__file__).with_name('compare.py').read_bytes()).hexdigest(),'runner changed')
    logs=list(map(json.loads,(folder/'summary.ndjson').read_bytes().splitlines()))
    order=[]
    for rep in range(1,n+1):
        for i,r in enumerate(rates):
            j=(rep-1+i)%4
            order.extend((rep,a,r) for a in arms[j:]+arms[:j])
    check(order==[(z['rep'],z['arm'],z['rate']) for z in logs],'unbalanced arms or missing cell')
    reps={};seq={};events={};allrows=[];obsblocks=0
    for z,(rep,arm,rate) in zip(logs,order,strict=True):
        prefix=f'{rep}_{arm}_{rate}'
        blocks=csvread(folder/(prefix+'_blocks.csv'))
        peers=json.loads((folder/(prefix+'_peers.json')).read_bytes())
        offers=csvread(folder/(prefix+'_tx.csv')) if rate else []
        check(len(offers)==sec*rate==z['sent'] and z['seconds']==sec and z['drain_limit_s']==15,'offer count')
        check([int(t['index']) for t in offers]==list(range(len(offers))),'order')
        chain=[t['tx_sha256'] for t in offers]
        check(all(map(hexd,chain)) and len(set(chain))==len(chain) and hexd(z['genesis_sha256']) and hexd(z['inputs_sha256']),'input identity')
        key=(z['inputs_sha256'],chain)
        check(seq.setdefault((rep,rate),key)==key,'unequal request bytes')
        mem=peers[0]['members']
        check(len(mem)==len(set(v[0] for v in mem))==4 and all(v[1]==z['native_power']==1 for v in mem),'voting authority')
        spec=(z['genesis_sha256'],mem)
        check(reps.setdefault(rep,spec)==spec,'unequal genesis or voters')
        tip=blocks[-1];tipH=int(tip['h']);span=1000*sec
        check([int(b['h']) for b in blocks]==list(range(tipH-len(blocks)+1,tipH+1)) and int(blocks[0]['h'])>=7,'chain interval')
        check([p['peer'] for p in peers]==[0,1,2,3] and all((p['height'],p['id'],p['root'],p['members'])==(tipH,tip['id'],tip['app_hash'],mem) for p in peers),'different peer tips')
        check(tipH==z['common_tip'] and z['tip_block_and_app_hash_agree'],'common tip')
        reached={int(b['h']):[] for b in blocks};lats=[];lag=[];by=0
        for t in offers:
            d=float(t['dispatch_ms']);ack=float(t['ack_ms']);lag.append(d-int(t['index'])*1000/rate)
            check(ack>=d>=0 and int(t['tx_bytes'])>0 and int(t['code'])==0,'dispatch or CheckTx')
            if t['height']:
                h=int(t['height']);b=blocks[h-int(blocks[0]['h'])]
                u=float(t['observed_ms']);l=float(t['latency_ms'])
                check(h==int(b['h']) and u==float(b['t_ms']) and abs(u-d-l)<.00101 and l>=0,'detection time')
                reached[h].append(int(t['tx_bytes']));lats.append(l);by+=int(u<=span)
            else:check(not t['observed_ms'] and not t['latency_ms'],'partial observation')
        eligible=matches=cum=0;last_t=-1e9;prev=None
        for b in blocks:
            h=int(b['h']);users=int(b['user']);e=int(b['event_base64_bytes']);r=int(b['commit_round']);path=int(b['path_bytes']);m=int(b['marker_bytes'])
            cum+=users;u=float(b['t_ms'])
            check(hexd(b['id']) and last_t<=u and r>=0 and int(b['proposer']) in range(4),'block')
            last_t=u
            check(users==len(reached[h]) and int(b['executed_ok'])==users+int(arm!='P')+int(arm=='T'),'execution count')
            check(int(b['block_bytes'])>int(b['data_bytes'])==sum(reached[h])+path+m,'payload accounting')
            check((path>0)==(arm=='T') and (m>0)==(arm!='P') and (e>0)==(arm!='P'),'control metadata')
            if arm=='T':check(0<=int(b['creation_round'])<=r,'creation vs decision')
            else:check(not b['creation_round'],'spurious path')
            if arm!='P':
                check(int(b['accepted_ids'])==cum and int(b['predicted_next']) in range(4),'application history')
                check(base64.b64decode(b['app_hash'],validate=True).hex().upper()==b['marker_root'],'marker vs app hash')
                if prev and r==0:
                    eligible+=1;matches+=int(prev['predicted_next']==b['proposer'])
            prev=b
        if arm in ['D','T']:check(matches==eligible,'wrong author')
        w=[b for b in blocks if 0<float(b['t_ms'])<=span];obsblocks+=len(w)
        want=dict(check_ok=len(offers),observed=len(lats),by_deadline=by,rate_observed=by/sec,
              p50_ms=quantile(lats,.5),p95_ms=quantile(lats,.95),p99_ms=quantile(lats,.99),
              dispatch_late_ms_max=round(max(lag),3) if lag else None,blocks=len(w),blocks_s=len(w)/sec,
              bytes_block_median=median(int(b['block_bytes']) for b in w),
              path_bytes_median=median(int(b['path_bytes']) for b in w),
              bytes_marker_median=median(int(b['marker_bytes']) for b in w),
              later_rounds=sum(int(b['commit_round'])>0 for b in blocks),last_event_b64=int(tip['event_base64_bytes']),
              round0_comparisons=eligible,round0_matches=matches)
        for field,v in want.items():check(z[field]==v,f'{prefix} {field} {v} != {z[field]}')
        events[(rep,rate,arm)]=z
    check(len(set(v[0] for v in reps.values()))==n,'genesis reuse across replicates')
    for i in range(1,n+1):
        for r in rates:check(seq[i,r][1]==seq[i,max(rates)][1][:sec*r],'workload prefix')
    def describe(values):
        v=[x for x in values if x is not None]
        return [round(x,4) for x in (median(v),min(v),max(v))] if v else None
    table=[]
    fields=['blocks_s','rate_observed','p50_ms','p95_ms','p99_ms','bytes_block_median','path_bytes_median','last_event_b64','dispatch_late_ms_max']
    for r in rates:
        for arm in arms:
            cells=[events[i,r,arm] for i in range(1,n+1)]
            table.append(dict(rate=r,arm=arm,**{k:sum(e[k] for e in cells) for k in ['sent','observed','by_deadline','round0_comparisons','round0_matches','later_rounds']},
                **{k:describe([e[k] for e in cells]) for k in fields}))
        for i in range(1,n+1):
            d,t=events[i,r,'D'],events[i,r,'T']
            pair=dict(rep=i,rate=r)
            for k in fields:
                pair[k]=round(t[k]-d[k],4) if t[k] is not None and d[k] is not None else None
            allrows.append(pair)
    delta=[dict(rate=r,**{k:describe([z[k] for z in allrows if z['rate']==r]) for k in fields}) for r in rates]
    return dict(order='median,minimum,maximum across runs or within-repetition T minus D differences',runs=len(logs),replications=n,seconds=sec,window_blocks=obsblocks,totals={k:sum(e[k] for e in logs) for k in ['sent','check_ok','observed','by_deadline','later_rounds']},arms=table,paired=delta),allrows
def confirm(folder,write=False):
    s,p=summary(folder);out=io.StringIO(newline='')
    w=csv.DictWriter(out,fieldnames=list(p[0]),lineterminator='\n');w.writeheader();w.writerows(p)
    for name,t in [('paired.csv',out.getvalue()),('tables.json',json.dumps(s,indent=2)+'\n')]:
        if write:(folder/name).write_bytes(t.encode())
        else:check((folder/name).read_bytes().replace(b'\r\n',b'\n')==t.encode(),'wrong derived table')
    return s
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path);p.add_argument('--write',action='store_true')
    a=p.parse_args();s=confirm(a.folder,a.write)
    print(json.dumps({k:s[k] for k in ['runs','seconds','totals','paired']}))
