"""Profile sequential local storage phases in a separate diagnostic cohort.
Use python code/storage_cost.py NEW_DIRECTORY [--pilot] from project root.
The original code and the revised code are never changed in place.
"""
import argparse, csv, gzip, json, statistics, io
from pathlib import Path
import regress as r
from matrix import once
def before(s,key,txt):
    return once(s,key,txt+'\n'+key)
def after(s,key,txt):
    return once(s,key,key+'\n'+txt)
def profile(work,fixed):
    f=work/'experiments/code/bft_prototype/replica.mjs'
    s=f.read_text(encoding='utf8')
    before_loop="""const timings=[];
process.on('exit',() => {
  fs.writeFileSync(path.join(dataDir,"phase.json"),JSON.stringify(timings));
});
function at(){return process.hrtime.bigint();}
"""
    s=before(s,'function event(type, details = {}) {',before_loop)
    if fixed:
        store=f.with_name('checkpoint.mjs')
        local=store.read_text(encoding='utf8')
        local=after(local,'  save(previous, next, proposal, votes) {','    const p=this.profile; p.j=process.hrtime.bigint();')
        local=before(local,'      fs.fsyncSync(fd);','      p.sync=process.hrtime.bigint();')
        local=after(local,'      fs.fsyncSync(fd);','      p.synced=process.hrtime.bigint();')
        local=before(local,'    this.install(next);','    p.i=process.hrtime.bigint();')
        local=before(local,'    this.phase = "rename";','    if(this.profile)this.profile.r=process.hrtime.bigint();')
        local=before(local,'    this.phase = "readback";','    if(this.profile)this.profile.b=process.hrtime.bigint();')
        store.write_text(local,encoding='utf8')
        call='  persistCandidate(next, proposal, acceptedVotes);'
        s=before(s,call,'  const p=store.profile={start:at()};')
        s=after(s,call,'  p.done=at();')
        last='  saveMetrics();\n  if (autoDriveUntilHeight'
        s=once(s,last,'''\n  const m=at();
  saveMetrics();
  const finish=at();
  timings.push([Number(state.height),Number(p.j-p.start),Number(p.i-p.j),Number(p.synced-p.sync),
    Number(p.r-p.i),Number(p.b-p.r),Number(p.done-p.b),Number(finish-m)]);
  if (autoDriveUntilHeight''')
    else:
        s=before(s,'  fs.renameSync(temp, statePath);','  const ren=at();')
        s=after(s,'  fs.renameSync(temp, statePath);','  const m=at();')
        s=before(s,'  metrics.persist_ns = (BigInt(metrics.persist_ns) + (process.hrtime.bigint() - started)).toString();',
                 '''  const finish=at();
  if (state.height!=="0" && Number(state.height)>timings.length)
    timings.push([Number(state.height),0,0,0,Number(ren-started),Number(m-ren),0,Number(finish-m)]);''')
    f.write_text(s,encoding='utf8')
def run_one(out,rep,arm,position):
    with r.tempdir() as t:
        work=Path(t)
        fixed=arm=='new'
        ex=r.extract(work,fixed)
        profile(work,fixed)
        r.ports_free(19241)
        r.run(work,['experiments/runners/run_censorship_network.mjs'],330)
        rd=ex/r.base/'run'
        info=json.loads((ex/r.base/'result.json').read_bytes())
        r.must(info['status']=='PASS' and info['state_root']==r.orig['state_root'],'campaign')
        checked=[]
        for n in r.ids:
            d=rd/n
            commits=r.commits((d/'events.ndjson').read_bytes())
            r.must([r.seqkey(x) for x in commits]==r.truth,'nonidentical commit')
            r.must((d/'state.json').read_bytes()==r.entry(r.base+'run/'+n+'/state.json'),'image')
            data=json.loads((d/'phase.json').read_bytes())
            r.must([p[0] for p in data]==list(range(1,2001)),'phase observations')
            for h,a,b,c,i,ren,rb,met in data:
                r.must(b>=c and min(i,ren,met)>=0 and (min(a,b,c,rb)>0 if fixed else max(a,b,c,rb)==0),'monotone timers')
                checked.append([n,h,a,b,c,i,ren,rb,met,a+b+i+ren+rb])
        content=io.StringIO()
        w=csv.writer(content,lineterminator='\n')
        w.writerow(['replica','h','intent_ns','journal_ns','fsync_inside_journal_ns','image_ns','replace_ns','check_ns','metrics_ns','storage_ns'])
        w.writerows(checked);raw=content.getvalue().encode()
        file=out/(str(rep)+'_'+arm+'.csv.gz')
        with gzip.open(file,'xb') as f:f.write(raw)
        report=dict(rep=rep,arm=arm,position=position,observations=len(checked),root=info['state_root'],sha256=r.sha(raw),
                    ns_per_op=statistics.mean(row[-1] for row in checked),median_ns=statistics.median(row[-1] for row in checked))
        with (out/'summary.ndjson').open('a',encoding='utf8') as f:f.write(json.dumps(report)+'\n')
        r.report('phases',**report)
def main(args):
    args.out.mkdir(parents=True,exist_ok=False)
    for rep in range(1,2 if args.pilot else 5):
        for i,arm in enumerate(('old','new') if rep%2 else ('new','old'),1):run_one(args.out,rep,arm,i)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('--pilot',action='store_true')
    main(p.parse_args())
