"""Diagnostic ABCI application visits by stage. All validator, sender and
application binaries match the uninstrumented trial. Only the ABCI endpoint
is a local counting wrapper. Do not use this campaign for speed estimates.
"""
from pathlib import Path
import argparse,os,sys,json,base64,hashlib,tempfile,gzip,subprocess
from contextlib import ExitStack
from collections import Counter
from bench import old,here,check,packed,log,sha,read,b64,comfiles,observed
from evaluate import emit,rng,csvblob,run_metrics,un
def order(phase):
    rates=[64] if phase=='probe' else [0,8,64,256]
    labels='ADT'
    return [[j+1,r,labels[(i+j+k+2)%3],4 if phase=='probe' else 8]
             for j in range(1 if phase=='probe'else 3)for k,r in enumerate(rates)for i in range(3)]
def sources():
    return {k:sha(here/k)for k in ['meter.go','visits.py','bench.py','sender.go']}
def stats(row,arm,n):
    tip=row['Blocks'][-1]['Height'];gen=row['First']
    seen={z['Height']:z['Users'] for z in row['Blocks']}
    tags=['new','recheck','prepare','process','finalize']
    checked=sum(map(len,seen.values()))
    counts=Counter();bad=0
    for peer,w in enumerate(row['Calls']):
        total=Counter()
        finished=0
        for stage,h,ids,code in w:
            check(stage in tags and all(0<=v<n for v in ids)and len(set(ids))==len(ids),'foreign input')
            if stage in ('new','recheck'):
                check(h==0 and len(ids)==1,'CheckTx item')
                bad+=int(code!=0)
            else:
                check(code==0 and 0<h<=tip,'bad request')
                if stage=='finalize':
                    check(h==finished+1 and ids==seen.get(h,[]),'missing finalization')
                    finished=h
            total[stage]+=len(ids)*(2 if stage=='prepare'else 1)
        check(finished==tip and total['finalize']==checked,'incomplete finalization trace')
        counts.update(total)
    check(len(row['Calls'])==4 and counts['prepare']>=2*checked,'missing author')
    return dict(over_four=dict((k,counts[k])for k in tags),at_tip=checked,planned=n,rejections=bad,
        calls=sum(counts.values()),per_input=round(sum(counts.values())/(4*n),6)if n else None)
def sample(home,arm,rate,dur,sender,inputs,g,meter):
    processes=[]
    with tempfile.TemporaryDirectory(prefix='v-',dir=home)as wd,ExitStack()as stack:
        folder=Path(wd)
        try:
            for i in range(4):
                old.spawn(folder,[meter,str(i),arm,home/'p/input.ndjson'],processes,stack,'count'+str(i))
            old.boot(home,arm,folder,processes,stack)
            output=folder/'raw.json'
            done=subprocess.run([sender,home/'p/input.ndjson',arm,str(rate),str(dur),output],cwd=folder,
              capture_output=True,env=old.env,timeout=dur+75,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            check(done.returncode==0,'sender '+done.stderr.decode(errors='replace').split('goroutine')[0][:130])
            row=read(output)
            observed(row,arm,inputs,g,folder)
            check(all(c.poll() is None for c in processes),'child exited')
            row['Calls']=[]
            for i in range(4):
                at=[]
                for line in (folder/f'item-{i}.ndjson').read_bytes().splitlines():
                    event=json.loads(line);at.append(event)
                    if event[0]=='finalize' and event[1]==row['Blocks'][-1]['Height']:break
                row['Calls'].append(at)
            return row
        except Exception:
            for f in folder.glob('count*.log'):
                s=f.read_text(errors='replace')
                if s:print(s[:160],flush=True)
            raise
        finally:old.finish(processes)
def run(base,out,phase):
    root=base/'t'
    old.B=b=base/'bin';old.T=t=root/'bin'
    old.env={k:v for k,v in os.environ.items() if k.upper()in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
    old.env['GOMAXPROCS']='2'
    scratch=root/'trials';scratch.mkdir(exist_ok=True)
    sender=root/'sender.exe';meter=root/'meter.exe'
    plan=dict(phase=phase,order=order(phase),binary=comfiles(b,t),meter=sha(meter),sender=sha(sender),inputs=sources())
    identities(plan)
    out.mkdir(exist_ok=False,parents=True)
    (out/'plan.json').write_text(json.dumps(plan,indent=2)+'\n')
    for rep in sorted(set(z[0]for z in plan['order'])):
        sel=[v for v in plan['order']if v[0]==rep]
        with tempfile.TemporaryDirectory(prefix='m-',dir=scratch)as wd:
            home=Path(wd)
            inputs,_,_=old.fresh(home,max(v[1]*v[3] for v in sel))
            for i,ip in enumerate(old.ips):
                cfg=home/f'net/node{i}/config/config.toml'
                src=cfg.read_text();target='tcp://'+ip+':26658'
                check(src.count(target)==1,'ABCI configuration')
                cfg.write_text(src.replace(target,'tcp://'+ip+':26660'))
            gs=[(home/f'net/node{i}/config/genesis.json').read_bytes()for i in range(4)]
            check(len(set(gs))==1,'different genesis')
            g=json.loads(gs[0]);x=dict(genesis=base64.b64encode(gs[0]).decode(),inputs=[base64.b64encode(v).decode() for v in inputs],
                 policy=read(home/'p/policy-public.json'),rules=read(home/'t/rules.json'))
            fixture=packed(out/f'input-{rep}.json.gz',x)
            for j,r,arm,dur in sel:
                name=f'{rep}-{r}-{arm}.json.gz'
                z=dict(rep=j,rate=r,arm=arm,seconds=dur,fixture=fixture,file=name)
                try:
                    check(comfiles(b,t)==plan['binary'] and sha(sender)==plan['sender']and sha(meter)==plan['meter'],'modified tool')
                    row=sample(home,arm,r,dur,sender,inputs,g,meter)
                    diag=stats(row,arm,r*dur)
                    z.update(status='ok',sha256=packed(out/name,row),stats=dict(observed=diag['at_tip']),diagnostic=diag)
                    print(j,r,arm,diag,flush=True)
                except Exception as e:
                    z.update(status='failed',reason=type(e).__name__);log(out/'runs.ndjson',z);raise
                log(out/'runs.ndjson',z)
def identities(plan):
    src=here.parents[1]/'evidence/recovery3';frozen=read(src/'freeze.json');rebuilt=read(src/'rebuilt.json')
    for name,h in plan['binary'].items():
        arm,k=name.split('/')
        b=frozen['build']['binaries'] if arm=='T' else frozen['comparators']
        check(b[k+'.exe']==h,'changed arm')
    check(plan['inputs']==sources() and sha(Path(old.__file__))==frozen['files']['compare.py'],'source mismatch')
    check(plan['sender']==rebuilt['sender']and plan['meter']==rebuilt['meter'],'observer')
def audit(folder,write):
    pl=read(folder/'plan.json');identities(pl)
    logs=list(map(json.loads,(folder/'runs.ndjson').read_bytes().splitlines()))
    check(pl['order']==order(pl['phase'])==[[z['rep'],z['rate'],z['arm'],z['seconds']]for z in logs],'order')
    rows=[];genes=set()
    for j in sorted(set(z['rep']for z in logs)):
        fx=[z for z in logs if z['rep']==j]
        check(len({z['fixture']for z in fx})==1,'different inputs')
        x=un(folder/f'input-{j}.json.gz',fx[0]['fixture']);inputs=[b64(b)for b in x['inputs']]
        g=json.loads(b64(x['genesis']))
        check(g['chain_id']not in genes,'reused genesis');genes.add(g['chain_id'])
        for z in fx:
            a=z['arm'];r=z['rate'];w=z['seconds'];k=f'{j}-{r}-{a}.json.gz'
            check(z['status']=='ok' and z['file']==k,'unexpected row')
            raw=un(folder/k,z['sha256']);v=stats(raw,a,w*r)
            check(v==z['diagnostic']and v['at_tip']==z['stats']['observed']==run_metrics(raw,inputs,g,r,w,a)['observed'],'counter')
            rows.append(dict(rep=j,rate=r,arm=a,planned=w*r,finalized=v['at_tip'],calls=v['calls'],per_input=v['per_input'],**v['over_four'],rejections=v['rejections']))
    stats_out=[]
    for r in sorted(set(z['rate']for z in logs)):
        for a in 'ADT':
            f=[z for z in rows if z['arm']==a and z['rate']==r]
            stats_out.append(dict(rate=r,arm=a,repeats=len(f),per_input=rng([v['per_input']for v in f]),calls=sum(v['calls']for v in f),
                planned=sum(v['planned']for v in f),seen=sum(v['finalized']for v in f)))
    report=dict(visits=stats_out,networks=len(rows),rejected=sum(v['rejections']for v in rows))
    emit(folder,'runs.csv',csvblob(rows),write);emit(folder,'tables.json',(json.dumps(report,indent=2)+'\n').encode(),write)
    print(json.dumps(report))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('operation',choices=['probe','count','audit'])
    p.add_argument('folder',type=Path);p.add_argument('--base',type=Path)
    p.add_argument('--write',action='store_true')
    a=p.parse_args()
    if a.operation=='audit':audit(a.folder,a.write)
    else:run(a.base.resolve(),a.folder.resolve(),a.operation)
