"""Build all four arms from the attached ten research inputs and the
pinned upstream module. This route needs no author repository, original
archive, credentials or prebuilt executables. Use a new short local path.
"""
from pathlib import Path
import sys, json, shutil, hashlib, subprocess, os, argparse
here=Path(__file__).resolve().parent
base=here.parent/'comet'
tcode=here.parent/'recovery3'
lock=here.parents[1]/'evidence/recovery3/freeze.json'
def check(b,s):
    if not b:raise ValueError(s)
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def read(p):return json.loads(p.read_bytes())
def run(root,skip_tests=False):
    root=root.resolve()
    check(not root.exists() and 'onedrive' not in str(root).lower(),'fresh local path outside OneDrive required')
    frozen=read(lock)
    for f,d in frozen['files'].items():check(sha(tcode/f)==d,'T source '+f)
    check(sha(base/'source.json')=='749f8c3eeee954b7f0f6ccf43b56b9616fb6a7495bf8ea211c2f085719bbdf29','release subset hash')
    sel=read(base/'source.json')
    for name,d in sel['files'].items():check(sha(base/'inputs'/name)==d,'D source '+name)
    root.mkdir(parents=True)
    env=dict(os.environ,CGO_ENABLED='0',GOTOOLCHAIN='local',GOENV='off',GOWORK='off',GOFLAGS='-buildvcs=false',GOMAXPROCS='2')
    def call(*args,cwd=root,capture=False):
        r=subprocess.run(list(map(str,args)),env=env,cwd=cwd,check=True,stdout=subprocess.PIPE if capture else None)
        if capture:return r.stdout
    v=call('go','version',capture=True).decode().strip()
    check('go1.26.5' in v,'pinned Go 1.26.5')
    pin=read(base/'inputs/UPSTREAM.json')
    module='github.com/cometbft/cometbft'
    check(pin['tag']=='v0.39.3'and pin['commit']=='49b82838fcca442b2445f76605c101609ed04130','commit')
    m=json.loads(call('go','mod','download','-json',module+'@'+pin['tag'],capture=True))
    check(m['Sum']=='h1:UegHXskZNomsijmm29nL5NkeXtnzkme6fg+q1hPQnEI=','CometBFT module checksum')
    stock=Path(m['Dir'])
    engine=root/'external/cometbft-v0.39.3'
    app=root/'code/cometbft_integration'
    bins=root/'bin';bins.mkdir()
    shutil.copytree(stock,engine,copy_function=shutil.copyfile)
    for name in sel['files']:
        (app/name).parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(base/'inputs'/name,app/name)
    patch=root/'normalized.patch';patch.write_bytes((app/pin['patch']).read_bytes().replace(b'\r\n',b'\n'))
    check(sha(patch)=='153837a18bb94631f866a79ba96818d6617f9eaec93d72056bd2a83595548951','patch')
    for opt in [['--check'],[]]:call('git','apply',*opt,patch,cwd=engine)
    ld='-X github.com/cometbft/cometbft/version.TMGitCommitHash='+pin['commit']
    for src,n in [(stock,'native'),(engine,'revised')]:
        call('go','build','-mod=readonly','-trimpath','-ldflags',ld,'-o',bins/(n+'.exe'),'./cmd/cometbft',cwd=src)
    if not skip_tests:
        call('go','test','-mod=readonly','-count=1','-run','^TestAccuChain','./state',cwd=engine)
        call('go','test','-mod=readonly','-count=1','./app','./workpolicy',cwd=app)
    (app/'cmd/control').mkdir()
    shutil.copyfile(base/'control.go',app/'cmd/control/main.go')
    call('gofmt','-w',app/'cmd/control/main.go')
    for f in ('accuchain-app','policytool','control'):
        call('go','build','-mod=readonly','-trimpath','-o',bins/(f+'.exe'),'./cmd/'+f,cwd=app)
    for k,h in frozen['build']['sources'].items():
        check(k.startswith(('code/cometbft_integration/','external/cometbft-v0.39.3/')),'source key')
    t=root/'t'
    call(sys.executable,'-B',tcode/'build.py',root,t,*(['--compile-only']if skip_tests else []))
    call('go','build','-trimpath','-o',t/'sender.exe',here/'sender.go')
    call('go','build','-mod=readonly','-trimpath','-o',t/'blocks.exe',here/'blocks.go',cwd=t/'external/cometbft-v0.39.3')
    call('go','build','-mod=readonly','-trimpath','-o',t/'meter.exe',here/'meter.go',cwd=t/'external/cometbft-v0.39.3')
    built=read(t/'manifest.json')
    check(frozen['build']['sources']==built['sources'],'T source mismatch')
    same_base=all(sha(bins/k)==h for k,h in frozen['comparators'].items())
    same_t=built['binaries']==frozen['build']['binaries']
    info=dict(toolchain=v,pinned_sources_match=True,base_binaries_match=same_base,T_binaries_match=same_t,
              sender=sha(t/'sender.exe'),blocks=sha(t/'blocks.exe'),meter=sha(t/'meter.exe'),tests=not skip_tests)
    print(json.dumps(info),flush=True)
    if v==frozen['build']['toolchain']:check(same_base and same_t,'binary mismatch')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--compile-only',action='store_true')
    a=p.parse_args();run(a.root,a.compile_only)
