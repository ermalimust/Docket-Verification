"""Recheck claimed medians from archived loopback trials or rerun on this CPU."""
from pathlib import Path
import argparse,os,tempfile,shutil,subprocess,statistics,json
D=Path(__file__).resolve().parent
def collect(src):
 app=src.resolve()/'code/cometbft_integration';data=D/'data/local4'
 ev=dict(os.environ,GOMAXPROCS='1',CGO_ENABLED='0',GOWORK='off',GOFLAGS='-buildvcs=false',GOTOOLCHAIN='local',GOENV='off',
         PERIOD_TIMING_INPUT=str(data/'input-1.json.gz'),PERIOD_TIMING_RUN=str(data/'1-1-joint.json.gz'))
 with tempfile.TemporaryDirectory()as t:
  p=Path(t)/'overlay.json';p.write_text(json.dumps({'Replace':{str(app/'app/timing_measurement_test.go'):str(D/'timing.go.txt')}}))
  x=subprocess.run([shutil.which('go'),'test','-mod=readonly','-count=1','-v','-overlay',p,'./app','-run','^TestMeasurementsPeriod$'],env=ev,cwd=app,text=True,capture_output=True)
  if x.returncode!=0:raise RuntimeError(x.stdout[-1150:]+x.stderr[-480:])
  return [json.loads(z[8:])for z in x.stdout.splitlines()if z.startswith('MEASURE ')]
def summary(rows):
 assert len(rows)==63
 result=[]
 for size in [0,16,64,128,256,512,1024]:
  sub=[x for x in rows if x['n']==size];assert sorted(x['rep']for x in sub)==list(range(1,10))
  for k in ['state','tag','marker','event','journal']:assert len({x[k] for x in sub})==1
  x={k:sub[0][k] for k in ['n','tag','marker','event','journal']}
  for m in ['check','prepare','process','finalize']:
   a=[s[m+'_ns']/1e6 for s in sub];x[m+'_ms']=[min(a),statistics.median(a),max(a)]
  result.append(x);print(size,x['event'],x['journal'],[round(z,3) for z in x['process_ms']])
 return result
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--src',type=Path);p.add_argument('--save',type=Path);a=p.parse_args()
 if a.src:
  rows=collect(a.src);out=dict(observations=rows,summary=summary(rows))
  if a.save:
   with a.save.open('x')as f:json.dump(out,f,indent=2)
 else:
  obj=json.loads((D/'results/timing.json').read_bytes());assert obj['summary']==summary(obj['observations'])

