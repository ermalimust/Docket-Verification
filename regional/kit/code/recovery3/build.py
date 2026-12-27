"""Apply the recovery-only diff to a checked copy of the pinned hybrid.
Use ../comet/build.py first. Keep the disposable output on a local disk.
"""
from pathlib import Path
import argparse, hashlib, shutil, subprocess, os, json, sys, re
here=Path(__file__).resolve().parent
engine='external/cometbft-v0.39.3'
application='code/cometbft_integration'
checks={
 engine+'/consensus/state.go':'f3e271613b995463dbca96cee5c1f3c6fdc85efda3edc1aeb7d358b64602af31',
 engine+'/state/execution.go':'64cae45e87ba75f623d048b657633c664bab764027448962f9d7447dea7661d9',
 engine+'/state/accuchain_scheduler.go':'a478365b1e2d95cd521dc651551239e73264f824d32f736cd8b80e519dc273ad',
 application+'/app/application.go':'ab43d0d3627ffd69d84a9dcd86f2f39b2c287ca12062bca1eef3f5b1bdc5eff8'}
def sha(b):return hashlib.sha256(b).hexdigest()
def require(v,s):
    if not v:raise ValueError(s)
def build(base,out,test=True,early=False,observe=False,intermediate=False):
    base=base.resolve();out=out.resolve()
    require(out!=base and out not in base.parents and all((base/x).resolve() not in out.parents and out!=(base/x).resolve() for x in [engine,application,'bin']), 'separate output')
    require(not (early and intermediate),'choose only one historical build')
    tag=out/'scratch-docket-t-v1'
    mode='T-1' if early else 'T-2' if intermediate else 'T-3'
    if observe and mode!='T-3':mode+='-observed'
    if not tag.exists():
        out.mkdir(parents=True,exist_ok=True)
        require(not list(out.iterdir()),'new build directory required')
        for path in [engine,application]:
            shutil.copytree(base/path,out/path,copy_function=shutil.copyfile)
        (out/'bin').mkdir()
        for k in ['native','policytool','control']:shutil.copyfile(base/f'bin/{k}.exe',out/f'bin/{k}.exe')
        tag.write_text('staging alone '+mode+'\n')
    require(tag.read_text()=='staging alone '+mode+'\n','invalid build tag')
    env=os.environ.copy()
    env.update(GOTOOLCHAIN='local',GOENV='off',GOWORK='off',CGO_ENABLED='0',GOFLAGS='-buildvcs=false',GOMAXPROCS='4')
    def cmd(*args,at=out,read=False):
        return subprocess.run(list(map(str,args)),check=True,cwd=at,env=env,stdout=subprocess.PIPE if read else None).stdout
    version=cmd('go','version',read=True).decode().strip()
    require('go1.26.5' in version,'toolchain pin')
    for path,want in checks.items():
        b=(base/path).read_bytes().replace(b'\r\n',b'\n')
        require(sha(b)==want,path)
        (out/path).write_bytes(b)
    diff=here/'recovery.patch'
    require(diff.is_file(),'missing core patch')
    if diff.is_file():
        for option in [['--check'],[]]:cmd('git','apply',*option,'--whitespace=nowarn',diff)
    files=list(checks)
    for d,target in [('docket','docket'),('consensus','consensus'),('state','state'),('keys','cmd/docket-keys'),('app','app'),('audit','cmd/docket-audit')]:
        for f in sorted((here/d).glob('*.go')):
            if (early or intermediate) and f.name=='docket_expiry_test.go':continue
            if early and f.name=='docket_terminal_test.go':continue
            k=(application if d=='app' else engine)+'/'+target+'/'+f.name
            require(k not in files and not (base/k).exists(),k)
            (out/k).parent.mkdir(exist_ok=True,parents=True)
            shutil.copyfile(f,out/k)
            files.append(k)
    if early or intermediate:
        undo=here/'idempotence.patch'
        for option in [['--check'],[]]:cmd('git','apply','-R',*option,'--whitespace=nowarn',undo)
    if early:
        undo=here/'terminal.patch'
        for option in [['--check'],[]]:cmd('git','apply','-R',*option,'--whitespace=nowarn',undo)
    if observe or not (early or intermediate):
        patch=here/'observe.patch'
        for option in [['--check'],[]]:cmd('git','apply',*option,'--whitespace=nowarn',patch)
    cmd('gofmt','-w',*files)
    if test:
        for mod,pkgs in [(engine,['./docket','./consensus','./state']),(application,['./app','./workpolicy'])]:
            cmd('go','test','-mod=readonly','-count=1','-run','TestDocket|TestAccuChain' if mod==engine else '.', '-v',*pkgs,at=out/mod)
    for folder,src,binary in [(engine,'cometbft','recovery'),(application,'accuchain-app','accuchain-app'),(engine,'docket-keys','keys'),(engine,'docket-audit','audit')]:
        if not (out/folder/'cmd'/src).is_dir():continue
        cmd('go','build','-mod=readonly','-trimpath','-ldflags','-X github.com/cometbft/cometbft/docket.Profile=T','-o',out/'bin'/(binary+'.exe'),'./cmd/'+src,at=out/folder)
    manifest=dict(toolchain=version,sources={k:sha((out/k).read_bytes()) for k in files},binaries={p.name:sha(p.read_bytes()) for p in sorted((out/'bin').glob('*.exe'))})
    (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print('Built isolated T from pinned H,',len(files),'source files,',len(manifest['binaries']),'binaries')
if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('base',type=Path);parser.add_argument('out',type=Path)
    parser.add_argument('--compile-only',action='store_true')
    parser.add_argument('--early',action='store_true',help='reconstruct T before the unsigned-WAL-tail extension')
    parser.add_argument('--intermediate',action='store_true',help='reconstruct T before per-round expiry deduplication')
    parser.add_argument('--observe',action='store_true',help='instrument record collisions and pause before proof delivery on request')
    args=parser.parse_args();build(args.base,args.out,not args.compile_only,args.early,args.observe,args.intermediate)
