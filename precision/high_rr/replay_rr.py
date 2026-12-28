"""Verify the additional high-load RR pairs separately, using the original
precision/verify.py checks on fixtures, votes, state, and native block replay.
Use --bins with a verified, rebuilt platform directory. Runs offline."""
from pathlib import Path
import argparse, json, os, sys
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/'harness'))
import matched_rr
from verify import (check,read,digest,lines,fixture,sender,schedule,trace,native_trace,program)
DESIGN="ea80ff27f908af7de1d654d5fee0c1a817cacbe765320bcdd7f390a9afcfde3d"

def campaign(folder,bins,release,protocol):
 from metrics import stats
 sysname='windows-amd64' if os.name=='nt' else 'linux-amd64'
 for exe in ['audit','blocks']:
  k=exe+('.exe'if os.name=='nt' else'')
  check(digest(bins/k)==release['expected'][sysname]['files'][k],'independent verifier executable')
 plan=read(folder/'plan.json');label=plan['suite'];mode=plan['mode']
 completed=read(folder/'verified.json');d=read(folder/'deployment.json')
 regional=mode=='five-host-ssh';check(regional or mode=='loopback','local or WAN')
 check(len(d['workers'])==4 and d['validated'] and d['mode']==mode,'deployment')
 if regional:
  check(all(worker=={'cpu':4,'os':'linux'}for worker in d['workers']),'host model')
  check(plan['binaries']['platform']=='linux-amd64'and plan['binaries']['files']=={k[4:]:v for k,v in release['components'].items() if k.startswith('bin/') and not k.endswith('.json')},'deployed binaries')
 else:
  # The post-processing block verifier changed its start height after the
  # diagnostic trials. It was never loaded in any measured process.
  platform=plan['binaries']['platform']
  for k,h in plan['binaries']['files'].items():
   check(h==release['expected'][platform]['files'][k],'loopback binaries')
 check(plan['drivers']=={k:h for k,h in release['components'].items()if k.endswith('.py')},'runner identity')
 check(regional and label in matched_rr.BATCHES, 'additional deployments only')
 check(digest(Path(matched_rr.__file__))==DESIGN, 'order script digest')
 check(plan['plan']==matched_rr.order(label)==protocol['order'][label], 'prespecified run order')
 check(plan['start']>protocol['utc'], 'the order must precede timing')
 decisions=[(i,j,c)for i,group in enumerate(plan['plan'],1)for j,c in enumerate(group,1)]
 a=lines(folder/'started.ndjson');b=lines(folder/'runs.ndjson')
 check(len(a)==len(b)==len(decisions)==completed['cells']and completed['suite']==label and completed['mode']==mode,'accounting')
 files={'verified.json','deployment.json','started.ndjson','runs.ndjson','plan.json'}
 detail=[];group=0
 for n,((i,j,c),s,t) in enumerate(zip(decisions,a,b),1):
  name=f'{i}-{j}-{c["tag"]or c["case"]}.json.gz'
  check(s['index']==n and s['group']==i and s['file']==name and s['cell']==c and all(t[k]==v for k,v in s.items()),'run order')
  if group!=i:
   p=folder/f'input-{i}.json.gz';files.add(p.name)
   got=digest(p);prepared=fixture(p);group=i
   check(len(prepared[0]['Inputs'])==max(x['rate']*x['seconds'] for x in plan['plan'][i-1]),'fixture size')
  check(got==s['fixture'],'fixture file hash')
  result=dict(suite=label,index=n,group=i,run=t['file'],cell=c,completed=t['status']=='ok')
  if result['completed']:
   p=folder/name;files.add(name)
   check(digest(p)==t['sha256'],'run file hash')
   r=read(p)
   check(r['cell']==c,'protocol configuration')
   a0,g,ids,_,_=prepared
   check(a0['subjects']==([min(ids)]if c['case']=='quiet'else ids[:1]*(len(ids)-1)+ids[1:]),'assigned work')
   check(plan['timeouts']==r['meta']['timeouts']==dict(timeout_propose='3s',timeout_prevote='1s',timeout_precommit='1s',
     timeout_propose_delta='500ms',timeout_prevote_delta='500ms',timeout_precommit_delta='500ms',timeout_commit='100ms',skip_timeout_commit=False),'runtime timeouts')
   seen=sender(a0,r)
   tr=schedule(*prepared,r)
   check(len(seen)==t['observed'] and len(tr)==t['blocks'],'stored counts')
   rec=trace(g,ids,r,tr)
   native=native_trace(a0,g,r,bins)
   result.update(metrics=stats(r,ids,seen,tr,rec),go=native)
   if c['case']=='quiet':
    from quiet import evaluate
    result['quiet']=evaluate(r,ids,tr,seen)
  else:
   check(t['status']=='failed','unknown failure record')
   result.update(reason=t['reason'],line=t['line'])
   if 'partial'in t:
    p=folder/('partial-'+name);files.add(p.name);check(digest(p)==t['partial'],'partial trace')
  detail.append(result);print(label,n,name,'checked' if result['completed'] else 'incomplete',flush=True)
 check(files=={p.name for p in folder.iterdir()},'unexpected or missing files')
 valid=sum(q['completed'] for q in detail)
 check(completed['captured']==valid and completed['failed']==len(detail)-valid,'denominator')
 native=program(bins,'blocks',folder) if valid else dict(runs=0,blocks=0,commit_signatures=0)
 check(native['runs']==valid and native['blocks']==sum(q['metrics']['verified_height'] for q in detail if q['completed']),'native replay extent')
 return dict(campaign=label,kind=mode,native=native,attempts=detail)

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--bins',type=Path,required=True)
 p.add_argument('--root',type=Path,default=HERE,help='folder containing data/ and results/')
 p.add_argument('--only',choices=matched_rr.BATCHES)
 p.add_argument('--record',action='store_true',help='write new results only if absent')
 a=p.parse_args()
 protocol=read(HERE/'protocol.json')
 release=read(ROOT/'release.json')
 for name in ('verify.py','metrics.py'):
  check(digest(ROOT/name)==release['analysis']['files'][name],'frozen analysis')
 for name,h in release['components'].items():
  if name.endswith('.py'):check(digest(ROOT/'harness'/name)==h,'frozen driver')
 check(protocol['design_sha256']==DESIGN and protocol['release']==release['deployment'],'frozen binaries')
 for name in [a.only] if a.only else matched_rr.BATCHES:
  result=campaign(a.root/'data'/name,a.bins,release,protocol)
  target=a.root/'results'/(name+'.json')
  if a.record:
   target.parent.mkdir(exist_ok=True)
   with target.open('x',encoding='utf8',newline='\n') as fd:
    json.dump(result,fd,separators=(',',':'))
    fd.write('\n')
  check(read(target)==result,'replay does not match stored metrics')
  print('Native replay:',name,result['native'],flush=True)
if __name__=='__main__':main()
