"""Print the historical order or verify all 18 collected cells for one profile.
This tool is offline. An execution label cannot prove physical geography.
"""
from pathlib import Path
from statistics import median
import argparse,sys,subprocess,csv,json,gzip,hashlib,re
from role import need
orders=((10,25,50,100,200,400),(400,200,100,50,25,10),(50,200,10,400,25,100))
def plan(profile,campaign):
    need(profile in ('G','L') and re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,63}',campaign),'campaign label')
    return [dict(order=6*(j-1)+k,profile=profile,campaign=campaign,rep=j,rate=r,
          archive=f'{campaign}-r{j:02}-lambda{r}.json.gz',
          command=f'python3 -B role.py run --campaign {campaign} --rep {j} --rate {r}')
          for j,v in enumerate(orders,1) for k,r in enumerate(v,1)]
def collect(folder,items):
    details=[];genes=set();binary=set()
    for p in items:
        f=folder/p['archive']
        obj=json.loads(gzip.decompress(f.read_bytes()))
        v=obj['version'];x=obj['results'];params=x['parameters']
        need(v['local'] is False and v['profile']==p['profile'],'local or wrong build')
        need(x['campaign_id']==p['campaign'] and x['replicate']==p['rep'] and x['lambda_target']==p['rate'],'cell identity')
        need(x['cell_id']+'.json.gz'==p['archive'],'cell name')
        need((params['warmup_seconds'],params['measurement_seconds'],params['tracer_every_admissions'],params['target_count'],params['maximum_active_tracers'])==(20,60,25,7,32),'parameters')
        g=obj['genesis']['state_root'];need(g not in genes,'reused genesis')
        genes.add(g);binary.add((v['node'],v['inputs']))
        need(len(binary)==1,'changed load generator or runtime')
        check=Path(__file__).with_name('verify_cell.mjs')
        summary=json.loads(subprocess.check_output(['node',check,f]))
        details.append(dict(**p,sha256=hashlib.sha256(f.read_bytes()).hexdigest(),**{k:summary[k] for k in
          ('measured_attempts','http_any','traced','complete','not_observed','common_heights','entries','checked_commit_signatures')},
          injected=x['injected_rate'],observed=x['goodput_committed_per_s'],conditional_p99_ms=x['latency_ms']['p99']))
    need(len(details)==18,'expected 18 finished cells')
    rows=[]
    for r in orders[0]:
        cells=[x for x in details if x['rate']==r]
        def stats(k):
            values=[x[k] for x in cells if x[k] is not None]
            if len(values)!=3:return None
            return [median(values),min(values),max(values)]
        rows.append(dict(rate=r,observed=stats('observed'),injected=stats('injected'),
           conditional_p99_ms=stats('conditional_p99_ms'),traced=sum(x['traced'] for x in cells),
           not_observed=sum(x['not_observed'] for x in cells)))
    return dict(scope='Cells marked non-local. Confirm location and host telemetry independently.',
        order='median, min, max across three runs. Latency conditions on completed tracers.',by_rate=rows,cells=details)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('mode',choices=['plan','collect']);p.add_argument('--profile',choices=['G','L'],required=True)
    p.add_argument('--campaign',required=True);p.add_argument('--folder',type=Path)
    a=p.parse_args();rows=plan(a.profile,a.campaign)
    if a.mode=='plan':
        w=csv.DictWriter(sys.stdout,fieldnames=list(rows[0]),lineterminator='\n');w.writeheader();w.writerows(rows)
    else:
        need(a.folder is not None,'set --folder')
        print(json.dumps(collect(a.folder,rows),indent=2))
