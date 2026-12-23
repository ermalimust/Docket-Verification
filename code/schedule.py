"""Run the local, synchronized scheduling controls from a clean scratch directory.
Use Python 3.12+ and Node.js >=22 on Windows. No pre-existing networks.
"""
from pathlib import Path
import sys, math, shutil, subprocess, tempfile, json, csv, os, socket, itertools
from contextlib import ExitStack
from collections import Counter
def check(x,msg):
    if not x:raise RuntimeError(msg)
def run_case(arm,scenario,rep,count):
    with tempfile.TemporaryDirectory(prefix="dsched_") as directory:
        wd=Path(directory).resolve()
        check('onedrive' not in directory.lower(),'isolated directory required')
        with ExitStack() as stack:
            for i in range(4):
                soc=stack.enter_context(socket.socket())
                soc.bind(('127.0.0.1',19341+i))
        ex=wd/'experiments'
        shutil.copytree(source/'experiments/code',ex/'code')
        (ex/'runners').mkdir(parents=True)
        shutil.copyfile(source/'experiments/runners/control_auth.mjs',ex/'runners/control_auth.mjs')
        shutil.copyfile(source/'schedule/run.mjs',ex/'runners/run.mjs')
        f=ex/'code/reference_model/reference_model.mjs'
        body=f.read_text(encoding='utf8')
        check(body.count('export function schedulerOpportunity(')==1,'adapter insertion')
        f.write_text(body.replace('export function schedulerOpportunity(','function originalSWRR(')
               +'\n'+(source/'schedule/view.mjs').read_text(encoding='utf8'),encoding='utf8')
        env={k:v for k,v in os.environ.items() if k.upper() in {'SYSTEMROOT','WINDIR','PATH','TEMP','TMP','COMSPEC','PATHEXT','LOCALAPPDATA','USERPROFILE'}}
        env.update(DOCKET_BENCH=arm, DOCKET_SCENARIO=scenario, DOCKET_HEIGHT=str(count))
        r=subprocess.run([node,'experiments/runners/run.mjs'],cwd=wd,env=env,capture_output=True,
                        text=True,encoding='utf8',errors='replace',timeout=200)
        if r.returncode!=0:
            for p in wd.rglob('stderr.log'):
                if p.stat().st_size:print(p.read_text(errors='replace')[-550:],file=sys.stderr)
            raise RuntimeError(r.stderr[-1600:])
        rows=[json.loads(x) for x in r.stdout.splitlines() if x.strip()]
        check(len(rows)==count,'length')
        # Independently check the observer variant and both SWRR mappings.
        prev=None;r=1;power=[0,0,0,0];prio=[0,0,0,0]
        for h,e in enumerate(rows,1):
            actor=int(e['first'][1])-1; win=int(e['author'][1])-1
            check(e['h']==h and len(set(e['signers'].split()))>=3,'event order or endorsement set')
            expected=1 if (scenario=='asymmetric' and h%5==0 and actor==0) else 0
            check(e['round']==expected,'unexpected timeout')
            if arm in ('history','RR'):
                if arm=='history' and prev:
                    eligible=sorted(set(prev['signers'].split())-{prev['author']})
                    check(e['first']==eligible[r%len(eligible)],'history choice')
                else:check(actor==r%4,'round robin')
                fallback=(r+1)%4
                if fallback==actor:fallback=(fallback+1)%4
                check(win==(fallback if expected else actor),'fallback')
            else:
                b,c=(2,3) if arm=='lowcap' else (1,64)
                weights=[b+min(c,value) for value in power]
                for k,winner in enumerate([actor,win][:1+expected]):
                    prio=[x+y for x,y in zip(prio,weights)]
                    check((not k or winner!=actor) and prio[winner]==max(y for i,y in enumerate(prio) if not k or i!=actor),'SWRR order')
                    prio[winner]-=sum(weights)
            prev=e
            r+=1+expected
            power[int(h>48)]+=1
        authors=[e['author'] for e in rows]
        lat=sorted(e['elapsed_ms'] for e in rows)
        return rows,dict(arm=arm,scenario=scenario,rep=rep,count=len(rows),first_round=sum(x['round']==0 for x in rows),
           median_ms=lat[math.ceil(.5*count)-1],p99_ms=lat[math.ceil(.99*count)-1],
           steps_per_active_s=1000*count/sum(lat),v1_first_half=authors[:48].count('v1'),v2_second_half=authors[48:].count('v2'),
           longest_run=max(len(list(v)) for _,v in itertools.groupby(authors)),authors=Counter(authors))
def start(out,arms,scenarios,reps,count):
    out.mkdir(parents=True,exist_ok=False)
    for rep in range(1,reps+1):
        for scenario in scenarios:
            series={}
            for arm in arms[rep-1:]+arms[:rep-1]:
                rows,summary=run_case(arm,scenario,rep,count)
                with (out/(scenario+'_'+arm+'_'+str(rep)+'.csv')).open('x',newline='',encoding='utf8') as f:
                    w=csv.DictWriter(f,fieldnames=rows[0].keys());w.writeheader();w.writerows(rows)
                with (out/'summary.ndjson').open('a',encoding='utf8') as f:f.write(json.dumps(summary)+'\n')
                series[arm]=rows
                print(json.dumps(summary),flush=True)
            check(len({tuple(r['work_id'] for r in rows) for a,rows in series.items() if a!='oracle'})==1,'common workload')
            if 'oracle' in arms and 'docket' in arms:
                for x,y in zip(series['oracle'],series['docket']):
                    check([x[f] for f in ['first','author','round']]==[y[f] for f in ['first','author','round']],'identical supplied weights')
if __name__=='__main__':
    source=Path(__file__).resolve().parent
    node=shutil.which('node.exe') or shutil.which('node')
    check(len(sys.argv)>1,'usage: python schedule.py NEW_DIR [--pilot]')
    pilot='--pilot' in sys.argv
    start(Path(sys.argv[1]),['RR','history','oracle','docket','lowcap'],
          ['asymmetric'] if pilot else ['uniform','asymmetric'],1 if pilot else 3,12 if pilot else 96)
