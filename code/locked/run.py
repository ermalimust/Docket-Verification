"""Use temporary, single-writer local directories for all interrupted replicas."""
import gzip,hashlib,json,shutil,subprocess,tempfile,sys,argparse
from pathlib import Path
here=Path(__file__).resolve().parent
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('--scratch',type=Path)
    p.add_argument('--repeat',type=int,default=3);p.add_argument('--sizes',default='4,7')
    p.add_argument('--cases',default='prepare,commit,timeout,prefix,handoff')
    a=p.parse_args();cases=[[n,c,i+1] for i in range(a.repeat) for n in map(int,a.sizes.split(',')) for c in a.cases.split(',')]
    if not all(n in (4,7) and c in ['prepare','commit','timeout','prefix','handoff'] for n,c,i in cases):raise ValueError('invalid setup')
    if a.output.exists():raise ValueError('use a fresh output')
    with tempfile.TemporaryDirectory(prefix='DocketLock_',dir=a.scratch) as temp:
        d=Path(temp).resolve()
        if 'onedrive' in str(d).lower():raise ValueError('use local temp')
        subprocess.run(['node',here/'run.mjs',json.dumps(cases)],cwd=d,check=True,timeout=len(cases)*50+10)
        b=(d/'witnesses.json.gz').read_bytes()
        if len(json.loads(gzip.decompress(b)))!=len(cases):raise ValueError('trial count')
        a.output.write_bytes(b)
        print(len(cases),'trials',hashlib.sha256(b).hexdigest())
