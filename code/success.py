"""Seven local replicas, three delivery conditions per fresh configuration. No production network or credentials.
python -B code/success.py NEW_OUT [--pilot]    Node 24, Python 3.12
"""
import itertools, os, sys, json, subprocess, argparse, gzip, hashlib, tempfile, socket, shutil
from pathlib import Path
from contextlib import ExitStack
code=Path(__file__).resolve().parent
def sha(x):return hashlib.sha256(x).hexdigest()
def raw(x):return json.dumps(x,separators=(',',':')).encode()
def must(cond,msg):
    if not cond: raise RuntimeError(msg)
def main(dest,pilot):
    node=shutil.which('node.exe') or shutil.which('node')
    must(node,'node missing')
    programs=[code/'success.py',code/'success.mjs',*sorted((code/'guarded/experiments').rglob('*.mjs'))]
    hashes={f.relative_to(code).as_posix():sha(f.read_bytes()) for f in programs}
    # Each ordering once. Distinct configurations are generated inside the node driver.
    arm_order=list(itertools.permutations((0,1,2)))
    ordered=[]
    for rep,arms in enumerate(arm_order[:1] if pilot else arm_order,1):
        ordered.append([dict(rep=rep,silent=flag) for flag in arms])
    plan={'node':subprocess.check_output([node,'-v'],text=True).strip(),'pilot':pilot,
          'source':hashes,'sets':ordered,'timeout_ms':800,'activation':7,'periods':4,'n':7,'q':5,'f':2}
    dest.mkdir(exist_ok=False,parents=True)
    (dest/'plan.json').write_bytes(raw(plan)+b'\n')
    env={k:v for k,v in os.environ.items() if k.upper() in
        {'PATH','SYSTEMROOT','WINDIR','TMP','TEMP','COMSPEC','USERPROFILE','PATHEXT','LOCALAPPDATA'}}
    index=[]
    for i,group in enumerate(ordered,1):
        with ExitStack() as cs:
            for port in range(19371,19378):
                s=cs.enter_context(socket.socket());s.bind(('127.0.0.1',port))
        with tempfile.TemporaryDirectory(prefix='DocketSuccess_') as wd:
            must('onedrive' not in wd.lower(),'temporary folder must be local')
            r=subprocess.run([node,str(code/'success.mjs'),raw(group).decode()],cwd=wd,env=env,
                             capture_output=True,timeout=380)
            if r.returncode: raise RuntimeError(r.stderr.decode('utf-8','replace')[-1800:])
            lines=r.stdout.splitlines()
            must(len(lines)==len(group),'incomplete')
            for j,line in zip(group,lines):
                must(not any(p in line.lower() for p in (b'private_key',b'control_token',b'private key',b'c:\\')),'non-public metadata')
                v=json.loads(line)
                must(v['job']==j,'order')
                f='r'+str(i)+'_'+str(j['silent'])+'.ndjson.gz'
                stream=gzip.compress(line+b'\n',mtime=0)
                (dest/f).write_bytes(stream)
                h=v['records'][0]['commits']
                index.append(dict(**j,file=f,sha256=sha(stream)))
                print(i,j['silent'],''.join(x['author'][1] for x in h[7:]),'certificates',sum(t['round'] for t in h[7:]),flush=True)
    (dest/'runs.ndjson').write_bytes(b''.join(raw(x)+b'\n' for x in index))
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('path',type=Path)
    parser.add_argument('--pilot',action='store_true')
    args=parser.parse_args();main(args.path,args.pilot)
