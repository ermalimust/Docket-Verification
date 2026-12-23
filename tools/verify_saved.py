"""Run saved-evidence checks in an isolated tree. Python 3.10+ with cryptography.
Optional --node also replays 350 signed journals and checks a new local fixture.
No component of this checker needs old signing keys, the old zip or internet.
"""
import argparse,csv,hashlib,io,json,math,os,shutil,subprocess,sys,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[1]
def require(ok,msg):
    if not ok:raise ValueError(msg)
def digest(f):
    h=hashlib.sha256()
    with f.open('rb') as src:
        for x in iter(lambda:src.read(1024**2),b''):h.update(x)
    return h.hexdigest()
def manifest():
    checks=root/'SHA256SUMS'
    if not checks.exists():return
    n=0;seen=set()
    for line in checks.read_text(encoding='utf8').splitlines():
        h,k=line.split('  ',1);path=(root/k).resolve()
        require(path.is_relative_to(root) and path.relative_to(root).as_posix()==k and k.casefold() not in seen and digest(path)==h,'manifest error '+k)
        seen.add(k.casefold())
        n+=1
    require(n>0,'empty manifest')
    print(n,'manifest entries match',flush=True)
def csv_match(a,b):
    def read(path):
        with path.open(encoding='utf-8-sig',newline='') as src:return list(csv.DictReader(src))
    x,y=read(a),read(b)
    require(len(x)==len(y),a.name+' length')
    for l,r in zip(x,y):
        require(set(l)==set(r),a.name+' columns')
        for k,v in l.items():
            if v==r[k]:continue
            try:
                same=math.isclose(float(v),float(r[k]),abs_tol=1e-9,rel_tol=1e-10)
            except ValueError:same=False
            require(same,a.name+' '+k)
def main(node):
    manifest()
    sources=json.loads((root/'audit/implementation.json').read_bytes())
    for f,s in sources['sha256'].items():
        require(digest(root/'code'/f)==s['revised'],'source hash '+f)
    guard=json.loads((root/'audit/event_guard.json').read_bytes())
    require(guard['applied_exactly'] and list(guard['sha256'])==list(sources['sha256']),'guard files')
    for f,s in guard['sha256'].items():
        require(digest(root/'code/guarded'/f)==s['guarded'] and s['measured']==sources['sha256'][f]['revised'],'guard digest '+f)
    output=json.loads((root/'evidence/verify-build.json').read_bytes())
    rebuilt=json.loads((root/'evidence/Go_rebuild.txt').read_text(encoding='utf8').strip().splitlines()[-1])
    require(output==rebuilt,'rebuild')
    require(sum(s.startswith('--- PASS: ') for s in (root/'evidence/Go_rebuild.txt').read_text().splitlines())==13,'Go checks')
    ref=[json.loads(s) for s in (root/'evidence/reference.ndjson').read_text().splitlines() if s]
    require(len(ref)==6 and all(v.get('match',v.get('matched_csv',True)) for v in ref),'reference checks')
    if node:
        cmd=[shutil.which('node.exe') or shutil.which('node') or 'node',str(root/'tools/check_bounds.mjs')]
        results=subprocess.check_output(cmd)
        require([json.loads(s) for s in results.splitlines()]==[json.loads(s) for s in (root/'evidence/bounds.ndjson').read_bytes().splitlines()],'arithmetic')
        extra=json.loads(subprocess.check_output([cmd[0],str(root/'code/verify_carry.mjs')]))
        require(extra==dict(journals=350,decisions=14034,timeoutCertificates=2024,commitVotes=53946,status='PASS'),'carry journals')
        print('signed scheduler replay',extra,flush=True)
        with tempfile.TemporaryDirectory(prefix='docket_replay_') as replaydir:
            scratch=Path(replaydir).resolve()
            require(scratch.parent==Path(tempfile.gettempdir()).resolve() and scratch.name.startswith('docket_replay_'),'invalid scratch')
            proof=json.loads(subprocess.check_output([cmd[0],str(root/'code/check_replay.mjs')],cwd=scratch))
            require(proof['status']=='PASS' and proof['reopened_final_height']==1191 and
                    proof['failed_attempts']==5 and proof['commit_observations_at_1190']==1,'local fixture')
            print('fresh local fixture (injected EPERM + timeout):',proof,flush=True)
    with tempfile.TemporaryDirectory(prefix='saved_docket_') as home:
        wd=Path(home)
        for part in ['code','tools','evidence']:
            shutil.copytree(root/part,wd/part,ignore=shutil.ignore_patterns('__pycache__','tables'))
        scripts=['check_pairs','check_results','check_diagnostics','check_clients','check_extended','check_component','check_guarded','check_reaudit']
        for name in scripts:
            if name=='check_reaudit':
                # Keep this archived regional table as input, never count it
                # as a locally recomputed summary.
                shutil.copyfile(root/'evidence/tables/regional.csv',wd/'evidence/regional_input.csv')
            run=subprocess.run([sys.executable,'-B','-X','utf8',str(wd/'tools'/(name+'.py'))],cwd=wd,capture_output=True)
            if run.returncode:
                sys.stderr.buffer.write(run.stderr[-3000:])
                raise RuntimeError(name+' failed')
            print(name,'PASS',flush=True)
        tables=wd/'evidence/tables';n=0
        for f in sorted(tables.iterdir()):
            counterpart=root/'evidence/tables'/f.name
            if f.suffix=='.csv':csv_match(f,counterpart)
            elif f.suffix=='.json':require(json.loads(f.read_bytes())==json.loads(counterpart.read_bytes()),'summary '+f.name)
            else:raise ValueError('unknown result '+f.name)
            n+=1
        require(n==29,'missing reports')
        print(n,'recomputed tables and summaries match',flush=True)
    subprocess.run([sys.executable,'-B','-X','utf8',root/'code/final/check_all.py',*(['--node'] if node else [])],check=True)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--node',action='store_true')
    main(p.parse_args().node)
