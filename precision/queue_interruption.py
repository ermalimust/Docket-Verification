"""Report an interrupted local queue collection separately. No imputation.
The recorded driver started the tenth cell before its controller stopped.
Its first nine complete networks are excluded from the new 28-network block."""
import sys,os,json,hashlib,argparse
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'queues'))
import run as q
v=q.v
def read(f):return json.loads(f.read_bytes())
def review(work,folder):
 manifest=read(folder/'plan.json')
 v.check(manifest['driver']==v.digest(ROOT/'queues/run.py') and manifest['adapter']==v.digest(ROOT/'queues/queueapp.go'),'driver hash')
 a=v.lines(folder/'started.ndjson');b=v.lines(folder/'runs.ndjson')
 wanted=[(t,m)for t in range(1,manifest['groups']+1)for m in q.choices(t)]
 v.check(len(a)==len(b)+1==10 and [(z['group'],z['mode'])for z in a]==wanted[:len(a)],'interrupted order')
 v.check(not (folder/a[-1]['file']).exists(),'interrupted file')
 result=[];bins=work/('windows-amd64'if os.name=='nt'else'linux-amd64')
 for initial,d in zip(a,b):
  v.check(d['status']=='ok'and all(d[k]==w for k,w in initial.items()),'log')
  f=folder/d['file'];p=folder/f"input-{d['group']}.json.gz"
  v.check(v.digest(f)==d['sha256']and v.digest(p)==d['fixture'],'file digest')
  z=v.read(f);x=v.fixture(p);cfg,g,ids,_,who=x;n,mix,rep=q.options(d['group'])
  v.check(len(ids)==n and mix==d['assignment'] and z['cell']==q.trial(n,mode=d['mode'],rep=rep,tag=d['mode'],rate=0,seconds=0),'plan')
  tr=v.schedule(*x,z,local_queue=True);v.check(len(tr)==40,'extent')
  native=v.native_trace(cfg,g,z,bins)
  seeds=list(range(2*n-2 if mix=='mixed'else n-1))
  queues=[[i for i in range(2*n-2,len(who))if who[i]==addr][:8]for addr in ids]
  v.check(z['Seed']==seeds and z['Queues']==queues,'backlog')
  pos=[0]*n;wins=[0]*n
  for h,blk in enumerate(z['Blocks'],1):
   j=ids.index(blk['Author']);items=seeds if h==1 else []
   if h>20:
    wins[j]+=1;items=queues[j][pos[j]:pos[j]+1];pos[j]+=len(items)
   v.check(blk['Users']==items,'service')
  result.append(dict(status='complete',group=d['group'],n=n,mode=d['mode'],items=pos,wins=wins,native=native))
 native=v.program(bins,'blocks',folder)
 v.check(native['runs']==len(b) and native['blocks']==40*len(b),'block extent')
 return dict(started=len(a),completed=len(b),incomplete=a[-1]['file'],included_in_primary=0,native=native,measured=result)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('work',type=Path);p.add_argument('--record',action='store_true')
 args=p.parse_args()
 r=review(args.work.resolve(),ROOT/'queue-interruption')
 target=ROOT/'results/queue-interruption.json'
 if args.record:
  with target.open('x',encoding='utf8',newline='\n') as f:json.dump(r,f,indent=2);f.write('\n')
 else:v.check(read(target)==r,'interruption receipt')
 print(r['native'],r['incomplete'],'excluded')
