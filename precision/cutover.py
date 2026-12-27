"""Reproduce application cutover outcomes using a test-only Go overlay."""
import tempfile,pathlib,subprocess,json,argparse,shutil
from pathlib import Path
D=Path(__file__).resolve().parent
def test(src):
 app=Path(src).resolve()/'code/cometbft_integration'
 with tempfile.TemporaryDirectory() as t:
  overlay=Path(t)/'overlay.json'
  overlay.write_text(json.dumps(dict(Replace={str(app/'app/period_cutover_test.go'):str(D/'cutover.go.txt')})))
  p=subprocess.run([shutil.which('go'),'test','-mod=readonly','-count=1','-overlay',str(overlay),'-v','./app','-run','^TestCutoverWindow$'],cwd=app,text=True,capture_output=True)
  if p.returncode:raise ValueError(p.stdout+'\n'+p.stderr)
  got=[json.loads(x[8:])for x in p.stdout.splitlines() if x.startswith('CUTOVER ')]
  assert len(got)==4
  for i,d in enumerate(got):
   n=d['period']
   assert [sum(x)for x in d['counts']]==[n]*3 and d['spent']==7+int(d['misissued'])
   assert d['stale_rejected']==3*n-1 and d['duplicate_rejected']==int(d['misissued'])*(3*n-1)
   assert d['counts'][0]==d['counts'][-1] and (d['counts'][1]==d['counts'][0])==bool(i%2==0)
   print(n,d['misissued'],[sum(r[:2]) for r in d['counts']])
  return got
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('src');p.add_argument('--record',action='store_true');a=p.parse_args()
 evidence=D/'cutover.json'
 x=test(a.src)
 if a.record:
  with evidence.open('x')as w:json.dump(x,w,indent=2)
 else:assert x==json.loads(evidence.read_bytes())

