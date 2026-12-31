"""Offline reviewer entry point for the precision-16 release. No workload is generated.
Use --build with the output of rebuild.py to replay original signatures and Go.
With --jar, rerun the bounded TLA+ models instead of just checking their records."""
import argparse,hashlib,json,os,subprocess,sys,platform
from pathlib import Path
R=Path(__file__).resolve().parent

def require(v,label):
    if not v:raise RuntimeError(label)

def sha(f):
    with f.open('rb') as stream:return hashlib.file_digest(stream,'sha256').hexdigest()

def run(script,*args):
    file=R/script
    print('Checking',file.relative_to(R),*(str(x.relative_to(R)) for x in args if isinstance(x,Path)and x.is_relative_to(R/'data')),flush=True)
    subprocess.run([sys.executable,'-B','-X','utf8',file.name,*map(str,args)],cwd=file.parent,check=True)

def checkmanifest():
    files={}
    for line in (R/'SHA256SUMS').read_text('utf8').splitlines():
        h,path=line.split('  ',1)
        f=R/path
        require(f.resolve().is_relative_to(R) and not f.is_symlink()and path not in files,'file name')
        require(sha(f)==h,'checksum '+path)
        files[path]=h
    actual={x.relative_to(R).as_posix() for x in R.rglob('*') if x.is_file()and '__pycache__'not in x.parts and x!=R/'SHA256SUMS'}
    require(actual==set(files),'missing or unlisted files')
    print(len(files),'release file hashes verified',flush=True)

def main():
    p=argparse.ArgumentParser()
    p.add_argument('--build',type=Path,help='result directory of rebuild.py')
    p.add_argument('--jar',type=Path,help='pinned TLA+ tools 1.8.0 JAR, optional')
    p.add_argument('--models-only',action='store_true')
    p.add_argument('--campaigns-only',action='store_true')
    p.add_argument('--only',nargs='+',help='limit campaign labels')
    a=p.parse_args()
    require(sys.flags.optimize==0,'run without -O')
    require(sys.version_info>=(3,11),'use Python >= 3.11')
    if a.campaigns_only:require(a.build and not a.models_only,'--campaigns-only needs --build')
    if not a.models_only:checkmanifest()
    release=json.loads((R/'release.json').read_bytes())
    jar=['--jar',a.jar.resolve()]if a.jar else []
    src=[]
    if a.build:
        b=a.build.resolve()
        tree=b/'tree'
        require(tree.is_dir(),'rebuild.py output required')
        src=['--src',tree]
        name='windows-amd64'if os.name=='nt' else 'linux-amd64'
        require(platform.machine().lower()in ('amd64','x86_64') and (sys.platform=='linux' or os.name=='nt'),'linux or windows x86_64')
        for tag,expected in release['expected'].items():
            for f,h in expected['files'].items():require(sha(b/tag/f)==h,'rebuild '+f)
    if not a.campaigns_only:
        run('math/period_check.py','--verify','period_results.json')
        run('math/finite_share.py')
        if a.build:
            run('math/go_period_parity.py',tree,'--verify','go_period_results.json')
            run('cutover.py',tree)
            run('durability.py',tree)
            run('wal_rotation.py',tree)
        run('timing.py')
        run('verify_rtt.py')
        run('math/chairman_example.py')
        run('math/silent_patterns.py')
        run('formal/public/verify_models.py',*jar)
        run('formal/public/verify_projection.py',*src,*(jar if a.build else []))
        run('formal/gap/verify_gap.py',*src)
        run('formal/availability/verify_propagation.py','--verify','propagation.json')
        run('formal/envelope/verify_envelope.py',*src)
    if a.models_only:
        print('Finite checks finished. Network captures and release manifest excluded in this mode.')
        return
    if a.build:
        folders=sorted([x for x in (R/'data').iterdir()if x.is_dir()])
        if a.only:
            folders=[x for x in folders if x.name in a.only];require({x.name for x in folders}==set(a.only),'unknown label')
        for folder in folders:
            evidence=R/'results'/(folder.name+'.json')
            if folder.name=='queues':
                run('queues/run.py',b,folder)
                require(sha(folder/'summary.json')==sha(evidence),'queue copy')
            else:
                checker='observer.py' if folder.name in ('localwal','logcheck') else 'verify.py'
                run(checker,folder,b/name,'--compare',evidence)
        if not a.only:
            run('queue_interruption.py',b)
            run('high_rr/replay_rr.py','--bins',b/name)
    for label in ('localwal','logcheck'):
        if (R/'data'/label).is_dir():run('observer.py',R/'data'/label)
    run('partial_check.py',*src)
    run('readgaps.py')
    run('earlier/check.py')
    run('recount.py')
    run('aggregate.py')
    run('rounding.py')
    if not a.campaigns_only:
        run('creator_rates.py')
        run('high_rr/check_rr.py')
        run('carousel/report.py')
        run('carousel/rows.py')
        run('private_queue/check.py',*(['--build',a.build.resolve()] if a.build else []))
        run('overload/report.py')
        run('reproduce.py','--quiet')
    print('All selected checks passed.')
    if not a.build:print('Recorded summaries and raw observation recount only. Use --build for native signature and code replay.')
    if not a.jar:print('TLC not run. Provide --jar for model checking.')
if __name__=='__main__':main()

