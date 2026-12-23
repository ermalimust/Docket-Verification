"""Separate what a block charges from the selected signers through decision.
Run audit.py first. Check the charged and extended bounds for every coalition
and prefix of complete blocks, and cross-check the recorded lock evidence.
"""
from pathlib import Path
from collections import defaultdict,Counter
from itertools import combinations
from audit import native_id,choose,projection,b64,need
import gzip,json,math,argparse

def measure(folder):
    results=list(map(json.loads,(folder/'runs.ndjson').read_bytes().splitlines()))
    pieces=Counter();size=defaultdict(list);seen_epochs=set()
    split=[];raw=[];firsts=Counter();gaps=Counter()
    for trial in results:
        if trial['status']!='ok':continue
        x=json.loads(gzip.decompress((folder/trial['file']).read_bytes()))
        n=x['n'];q=2*n//3+1;states=[json.loads(a) for a in x['states']]
        need(states[0]['timeout_epoch'] not in seen_epochs,'epoch reused')
        seen_epochs.add(states[0]['timeout_epoch'])
        members=[v['address'] for v in states[0]['validators']]
        b=states[0]['baseline'];cap=states[0]['cap']
        need((b,cap)==(1,64),'wrong credit profile')
        V=defaultdict(set);signals=defaultdict(set)
        for i,events in enumerate(x['events']):
            for e in events:
                v=e['data']
                if e['event']=='signed':
                    V[e['h'],e['r'],v['type'],native_id(v['block_id']) if v['block_id']['hash'] else ''].add(i)
                if e['event']=='sealed-tail':gaps[v['Kind']+str(v['Step'])]+=1
                if e['event']=='advance' and e['h']==5:
                    for qc in v['proof']['Path']:
                        signals[qc['Body']['Round']].update(s['Signer'] for s in qc['Votes'])
        seen=[];other=[];authors=[];designated=[];segments=[];w1=n*b;prevw=w1;deferred=0
        for h,(block,commit,state) in enumerate(zip(x['blocks'],x['commits'],states,strict=True),1):
            packet=b64(block['block']['data']['txs'][0])
            c=len(json.loads(packet)['Path']);d=int(commit['round'])
            rows=projection(states[h-2]) if h>1 else [dict(Address=a,Weight=b,Priority=0) for a in members]
            w=sum(r['Weight'] for r in rows)
            need(w>=prevw and c<=d<=128,'weight or round')
            prevw=w;X=set();current=[];part=[]
            for r in range(d+1):
                if r%n==0:
                    X.clear()
                    if part:segments.append(part);part=[]
                a=choose(rows,X);X.add(a);current.append(a)
                if r<=c:seen.append(a)
                else:other.append(a);part.append(a)
                if r==c:
                    need(a==block['block']['header']['proposer_address'],'wrong author')
                    need([v['Priority'] for v in rows]==[v['priority'] for v in state['validators']],'wrong debit')
            if part:segments.append(part)
            authors.append(current[c]);designated.append(current[d]);deferred+=int(c<d)
            if h==5:size[f'{n}-round-{c}'].append(len(packet))
            for k in range(1,n):
                bound=len(seen)*k*(b+cap)/(n*b+k*cap)+k*(n-k)/n*(1+math.log(w/w1))
                extra=sum(min(k,len(z)) for z in segments)
                for K in combinations(members,k):
                    count=sum(v in K for v in seen)
                    need(count<=bound+1e-9 and count+sum(v in K for v in other)<=bound+extra+1e-9,'service bound')
                    need(abs(sum(v in K for v in authors)-sum(v in K for v in designated))<=deferred,'author discrepancy')
                    pieces['coalition_prefixes']+=1
        cse=x['case'];a=native_id(x['blocks'][4]['block_id']);t=x['target']
        if cse.startswith('gap-'):firsts[cse+'-created-'+str(len(json.loads(b64(x['blocks'][4]['block']['data']['txs'][0]))['Path']))]+=1
        if cse in ('lock','gap-lock','signed','cert-crash','reproposal-crash','lock-conflict','no-guard','bad-guard','wrong-hrs','no-wal','bad-wal','bad-prefix'):
            e=next(v for v in x['events'][t] if v['event']=='resume-vote' and v['h']==5)['data']
            need(e['Lock']==a and len(V[5,e['LockRound'],1,a])>=q,'no signed lock quorum')
            pieces['locks_with_prevotes']+=1
        if cse=='lock-conflict':
            p=next(e['data']['proposal'] for z in x['events'] for e in z if e['event']=='envelope' and e['h']==5 and e['r']==1)
            alt=native_id(p['block_id'])
            row=[len(V[5,0,1,a]),len(V[5,0,2,a]),len(V[5,0,2,'']),len(V[5,1,1,a]),len(V[5,1,1,alt]),len(V[5,1,2,'']),len(V[5,2,2,a])]
            need(alt!=a and t in V[5,1,1,a] and row[:6]==[3,2,2,2,2,4] and row[6]>=q,'mixed vote trace')
            split.append(row)
        if cse=='late':
            need(len(V[5,0,2,a])>=q and len(signals[0])>=q,'missing timeout or commit')
            voters={x['genesis'][j]['address'] for j in V[5,0,2,a]}
            need(len(voters&signals[0])>=2*q-n,'no honest intersection')
            pieces['late_both_quorums']+=1
        pieces.update(dict(trials=1,heights=len(authors),charged=len(seen),outer=len(other),carried=deferred,
                different_signer=sum(u!=v for u,v in zip(authors,designated))))
    return dict(**pieces,control_bytes={k:[len(xs),min(xs),max(xs)] for k,xs in sorted(size.items())},mixed_votes=split,tail=gaps,gap_creation=firsts)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder',type=Path);p.add_argument('--write',action='store_true');a=p.parse_args()
    s=measure(a.folder);f=a.folder/'paths.json'
    if a.write:f.write_bytes((json.dumps(s,indent=2)+'\n').encode())
    else:need(s==json.loads(f.read_bytes()),'wrong path counts')
    print(json.dumps(s))
