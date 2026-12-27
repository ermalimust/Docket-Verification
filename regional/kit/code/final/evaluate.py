"""Recalculate each timed run from its clock records, then match only
complete four-arm replicates. Rates use wall windows, not eventual counts.
Neutral about consensus safety: replay.py checks that evidence separately.
"""
from pathlib import Path
import json,math,gzip,hashlib,base64,statistics,sys,io,csv,argparse
from collections import Counter
from statistics import median

def need(ok,s):
    if not ok:raise ValueError(s)
def sha(b):return hashlib.sha256(b).hexdigest()
def b64(s):return base64.b64decode(s,validate=True)
def pct(v,q):
    return sorted(v)[math.ceil(q*len(v))-1]if v else None
def per_ms(v,q):return pct(v,q)/1000 if v else None
def med(v):return median(v)if v else None
def r6(v):return None if v is None else round(v,6)
def run_metrics(x,data,g,rate,seconds,arm):
    n=rate*seconds;window=seconds*1000000
    need(x['Lanes']==32 and x['DrainSeconds']==25 and x['EndUs']>=window and x['Digest']==sha(b''.join(data[:n])),'sender settings')
    rs=x['Response'];bs=x['Blocks']
    need(len(rs)==n and bs and len(data)>=n and x['First']>=6,'dimensions')
    need([z['Height']for z in bs]==list(range(x['First']+1,x['First']+len(bs)+1)),'height gap')
    ids=sorted(v['address']for v in g['validators'])
    need(len(ids)==len(set(ids))==4 and {int(v['power'])for v in g['validators']}=={1},'membership')
    peers=x['Peers'];end=bs[-1]
    need(peers==[[j,end['Height'],end['Hash'],end['App'],b64(end['App']).hex().upper(),[[v,1]for v in ids]]for j in range(4)],'tip agreement')
    need((x['Initial']is None)==(arm=='P')and (not x['Initial'] or sha(b64(x['Initial']))==b64(x['PreApp']).hex()),'initial app')
    saw={};mark=[];path=[];last=-1;tips=0;matches=0;prev=None
    parent=x['Predecessor'];prior=x['PreApp'];blocks=[]
    for z in bs:
        h=z['Height'];u=z['Us'];users=z['Users'];r=z['Round'];e=z['Event']
        header=z['Wire']['header']
        need(header['proposer_address']==z['Author']in ids and int(header['height'])==h and header['chain_id']==g['chain_id']and
             header['last_block_id']==parent and header['app_hash']==b64(prior).hex().upper()and not z['Wire']['data']['txs'],'native header')
        need(last<=u<=window+25000000 and len(bytes.fromhex(z['Hash']))==32 and r>=0,'block clock')
        parent=dict(hash=z['Hash'],parts=z['Parts']);prior=z['App'];last=u
        for i in users:
            need(0<=i<n and i not in saw,'input mismatch or repeat')
            saw[i]=u
        marker=b64(z['Marker']);packet=b64(z['Path'])
        need((len(marker)>0)==(arm!='P')and (len(packet)>0)==(arm=='T') and (e>0)==(arm!='P'),'control data')
        need(z['Executed']==len(users)+int(arm!='P')+int(arm=='T')and z['Bytes']>z['Payload']==len(marker)+len(packet)+sum(len(data[i])for i in users),'payload size')
        if packet:
            po=json.loads(packet)
            need(0<=len(po['Path'])<=r and po['Base']['Height']==h and po['Base']['Version']=='docket-timeout-v1','creation charge')
        if marker:
            obj=json.loads(marker)
            need(obj['height']==h and obj['app_hash']==b64(prior).hex().upper() and z['Next']in ids and z['Accepted']==len(saw),'application marker')
            if prev and r==0:
                tips+=1;matches+=int(prev['Next']==z['Author'])
        if 0<=u<window:
            blocks.append(z);mark.append(len(marker));path.append(len(packet))
        prev=z
    if arm in 'DT':need(tips==matches,'wrong next proposer')
    lag=[];acks=[];lat=[];sched=[];codes=Counter();okby=0;outstanding=0;unknown=0
    first=[];last=[];byquarter=[];by=0
    for i,(t,a,c)in enumerate(rs):
        codes[c]+=1
        if c==-3:
            need(t==a==-1 and i not in saw,'dispatch deadline');continue
        need(0<=t<window and a>=t and t+2>=i*1000000/rate and c>=-2,'dispatch clock')
        lag.append(t-i*1000000/rate);acks.append(a-t)
        okby+=int(c==0 and a<window)
        if i in saw:
            u=saw[i]
            need(u>=t and c in [0,-1],'invalid observation')
            lat.append(u-t);sched.append(u-i*1000000/rate)
            by+=int(u<window)
            if i<n/4:first.append(u-t)
            if i>=n*3/4:last.append(u-t)
            unknown+=int(c==-1)
        if c==0 and a<window and saw.get(i,window)>=window:outstanding+=1
    for j in range(1,5):
        end=window*j//4
        ok={i for i,(t,a,c)in enumerate(rs)if c==0 and a<end}
        detected={i for i,v in saw.items()if v<end}
        byquarter.append(len(ok-detected))
    need(byquarter[-1]==outstanding,'cutoff')
    sent=len(lag);fully=(len(lat)==n and n>0)
    return dict(planned=n,sent=sent,ok=codes[0],unissued=codes[-3],unknown=codes[-1],
        rejected=sent-codes[0]-codes[-1],unknown_seen=unknown,ok_by=okby,by=by,observed=len(lat),
        ok_waiting=outstanding,ok_waiting_first=byquarter[0],ok_waiting_mid=byquarter[1],ok_waiting_third=byquarter[2],
        ok_missing=codes[0]-len(lat)+unknown,after_window=len(lat)-by,
        dispatch_s=r6(sent/seconds),accepted_s=r6(okby/seconds),observed_s=r6(by/seconds),blocks=len(blocks),blocks_s=r6(len(blocks)/seconds),
        interval_ms=r6((blocks[-1]['Us']-blocks[0]['Us'])/1000/(len(blocks)-1))if len(blocks)>1 else None,
        p50_ms=per_ms(lat,.5),p95_ms=per_ms(lat,.95),p99_ms=per_ms(lat,.99),
        all_p99_ms=per_ms(lat,.99)if fully else None,
        early_p50=per_ms(first,.5),late_p50=per_ms(last,.5),scheduled_p99_ms=r6(per_ms(sched,.99)),
        dispatch_lag_ms=r6(per_ms(lag,.99)),max_lag_ms=r6(max(lag)/1000)if lag else None,
        ack_ms=per_ms(acks,.99),queries_failed=x['PollErrors'],block_bytes=med([z['Bytes']for z in blocks]),
        marker_bytes=med(mark),path_bytes=med(path),last_event=bs[-1]['Event'],
        commits=len(bs),late_rounds=sum(z['Round']!=0 for z in bs),comparisons=tips,matches=matches)

def un(f,hashval):
    b=f.read_bytes();need(sha(b)==hashval,'modified trace '+f.name)
    return json.loads(gzip.decompress(b))
def csvblob(rows):
    w=io.StringIO(newline='');out=csv.DictWriter(w,fieldnames=list(rows[0]),lineterminator='\n')
    out.writeheader();out.writerows(rows);return w.getvalue().encode()
def rng(v):
    clean=[z for z in v if z is not None]
    if not clean:return None
    return [r6(z)for z in [median(clean),min(clean),max(clean)]]+[len(clean)]
def emit(folder,name,raw,write):
    path=folder/name
    if write:path.write_bytes(raw)
    else:need(path.read_bytes().replace(b'\r\n',b'\n')==raw,'stale summary '+name)
def evaluate(folder,freeze,write=False):
    from bench import design
    pl=json.loads((folder/'plan.json').read_bytes())
    logs=list(map(json.loads,(folder/'runs.ndjson').read_bytes().splitlines()))
    need(pl['order']==design(pl['design'])==[[r['rep'],r['rate'],r['arm'],r['seconds']]for r in logs],'missing or reordered attempts')
    need(pl['lanes']==32 and pl['drain']==25 and pl['commit_ms']==100 and pl['goproc']==2,'profile')
    for k,d in pl['binary'].items():
        pre,file=k.split('/')
        base=freeze['build']['binaries'] if pre=='T' else freeze['comparators']
        need(d==base[file+'.exe'],'not frozen')
    base=Path(__file__).resolve().parent
    need(pl['inputs']==dict(benchmark=sha((base/'bench.py').read_bytes()),sender=sha((base/'sender.go').read_bytes()),base=freeze['files']['compare.py']),'input source hash')
    combos={};genes=set();groups=[]
    used=set();failed=[];indices=set()
    for rep in sorted(set(z['rep']for z in logs)):
        sel=[z for z in logs if z['rep']==rep]
        item=f'input-{rep}.json.gz'
        need(len(set(z['fixture']for z in sel))==1,'fixture mismatch')
        fx=un(folder/item,sel[0]['fixture']);used.add(item)
        g=json.loads(b64(fx['genesis']));inputs=[b64(t)for t in fx['inputs']]
        need(len(set(inputs))==len(inputs)==max(z['rate']*z['seconds']for z in sel),'workload')
        key=sha(b64(fx['genesis']))
        need(key not in genes and fx['rules']['Chain']==g['chain_id'],'reused or wrong genesis');genes.add(key)
        for z in sel:
            rate=z['rate'];arm=z['arm'];name=f'{rep}-{rate}-{arm}.json.gz'
            need(z['file']==name and (rep,rate,arm) not in indices,'identity')
            indices.add((rep,rate,arm))
            if z['status']!='ok':
                failed.append([rep,rate,arm])
                if z.get('sha256'):un(folder/name,z['sha256']);used.add(name)
                continue
            row=un(folder/name,z['sha256']);used.add(name)
            st=run_metrics(row,inputs,g,rate,z['seconds'],arm)
            need(st==z['stats'],'metrics drift '+name)
            groups.append(dict(rep=rep,rate=rate,arm=arm,seconds=z['seconds'],**st))
            combos[rep,rate,arm]=st
    need(set(p.name for p in folder.glob('*.json.gz'))==used,'unlisted records')
    rates=sorted(set(t['rate']for t in logs))
    arms='PADT'
    counts=['planned','sent','ok','ok_by','rejected','unknown','unissued','observed','by','ok_missing','queries_failed','commits','late_rounds','comparisons','matches']
    series=['observed_s','dispatch_s','accepted_s','interval_ms','blocks_s','block_bytes','marker_bytes','path_bytes','last_event','ok_waiting','ok_waiting_first','ok_waiting_mid','ok_waiting_third','p50_ms','p95_ms','p99_ms','all_p99_ms','early_p50','late_p50','dispatch_lag_ms','max_lag_ms','ack_ms','scheduled_p99_ms']
    table=[];diff=[]
    for r in rates:
        for a in arms:
            rows=[t for t in groups if t['rate']==r and t['arm']==a]
            if not rows:continue
            table.append(dict(arm=a,rate=r,repeats=len(rows),sums={k:sum(z[k]for z in rows)for k in counts},
                values={k:rng([z[k]for z in rows])for k in series},complete=sum(z['observed']==z['planned'] for z in rows)))
        for a,b in [('P','A'),('A','D'),('P','T'),('D','T')]:
            pairs=[(combos[j,r,a],combos[j,r,b])for j in range(1,1+len(genes)) if (j,r,a)in combos and (j,r,b)in combos]
            pts={}
            for k in series:
                both=[(u[k],v[k])for u,v in pairs if u[k]is not None and v[k]is not None]
                if not both:continue
                pts[k]=dict(delta=rng([v-u for u,v in both]),pct=rng([100*(v/u-1) for u,v in both if u>0]),
                            higher=sum(v>u for u,v in both),lower=sum(v<u for u,v in both))
            diff.append(dict(start=a,end=b,rate=r,n=len(pairs),changes=pts))
    s=dict(format='Each list gives median, min, max and count. Delta = end - start within one repetition. Only all_p99_ms requires complete coverage.',
           attempts=len(logs),failed=failed,repeats=len(genes),summary=table,paired=diff,totals={k:sum(z[k]for z in groups)for k in counts})
    emit(folder,'runs.csv',csvblob(groups),write)
    emit(folder,'tables.json',(json.dumps(s,indent=1)+'\n').encode(),write)
    return s
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('folder',type=Path);p.add_argument('freeze',type=Path)
    p.add_argument('--write',action='store_true')
    a=p.parse_args();s=evaluate(a.folder,json.loads(a.freeze.read_bytes()),a.write)
    print(json.dumps({k:s[k]for k in ['attempts','totals','failed']}))
