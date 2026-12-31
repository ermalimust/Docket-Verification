"""No network. Check the trigger boundary, planned denominator and clock split."""
from pathlib import Path
import gzip,json,sys,tempfile
sys.path.insert(0,str(Path(__file__).resolve().parent/'harness'))
from design import STAGES,jobs,diagnostic
def require(x):
 if not x:raise ValueError('boundary regression')
def exercise(root):
 manifest=[]
 for tag in 'WPR':
  for i in range(3):
   # Exactly 95% is not below the cutoff. One absent request, one late,
   # or one missing at injection close changes a different diagnostic.
   n=(19,18,18)[i]
   if tag=='R':n=19
   sent=[[j*50000,j*50000+100,0]for j in range(n)]+[[-1,-1,-3]]*(20-n)
   blocks=[dict(Us=1000000,Users=list(range(n)))]
   if tag=='P' and i>0:
    sent[n]=[950000,960000,0]
    blocks.append(dict(Us=2950000,Users=[n]))
   if tag=='R':
    sent[0]=[250000,260000,0]
    blocks[0]['Users'].remove(0)
    blocks.append(dict(Us=2250000,Users=[0]))
   name=tag+str(i)+'.gz'
   row=dict(Blocks=blocks,Response=sent,cell=dict(rep=i+1,tag=tag,rate=20,seconds=1))
   (root/name).write_bytes(gzip.compress(json.dumps(row).encode()))
   manifest.append(json.dumps(dict(file=name,status='ok')))
 (root/'runs.ndjson').write_text('\n'.join(manifest))
 result=diagnostic(root)
 require(result['over']==dict(W=True,P=False,R=False))
 require(result['rows'][0][-1]==0 and result['rows'][1][-1]==1)
 require(result['rows'][-1][5:8]==[18,19,18])
if __name__=='__main__':
 for k,v in STAGES.items():
  plan=jobs('load'+str(k))
  require(all(sorted(x['tag']for x in col)==['P','R','W']for col in [*plan,*zip(*plan)]))
  require(all(x['rate']==k and x['seconds']==v and x['n']==4 and x['rate']*v<=196608 for g in plan for x in g))
 with tempfile.TemporaryDirectory() as t:exercise(Path(t))
 print('All orders, bounds, deadlines, denominators and trigger boundaries passed.')
