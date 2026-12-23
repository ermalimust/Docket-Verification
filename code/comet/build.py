"""Prepare the CometBFT controls from the pinned release, or instrument a new app copy.
Everything built here is a test binary for throw-away localhost networks.
Use Go 1.26.5, git and a new workspace. Set GOPROXY=off for a populated cache.
"""
import argparse, os, subprocess, sys, json, hashlib, zipfile, shutil, re
from pathlib import Path
HERE=Path(__file__).resolve().parent
ARCHIVE=Path('xuzhe-TDSC_260810_[expri]/release/reproducibility/Docket_Reproducibility_Package.zip')
TAG='v0.39.3'
COMMIT='49b82838fcca442b2445f76605c101609ed04130'
SUM='h1:UegHXskZNomsijmm29nL5NkeXtnzkme6fg+q1hPQnEI='
MODULE='github.com/cometbft/cometbft'
def must(flag,msg):
    if not flag: raise RuntimeError(msg)
def h(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def abci(source):
    def once(a,b):
        nonlocal source
        must(source.count(a)==1,a)
        source=source.replace(a,b)
    once('"sync"','"sync"\n\t"time"')
    once('mu        sync.Mutex','mu        sync.Mutex\n\tphase int\n\tcalls, nanos, failures [4]int64')
    for k,method in enumerate(('CheckTx','PrepareProposal','ProcessProposal','FinalizeBlock')):
        idx=source.index('func (application *Application) '+method+'(')
        start=source.index('defer application.mu.Unlock()',idx)+len('defer application.mu.Unlock()')
        source=source[:start]+f'\n\tapplication.phase={k}'+source[start:]
    # All calls under the existing application lock. Time only the verifier,
    # including its return, excluding decoding and bookkeeping.
    once('if err := workpolicy.VerifyClaim(application.config, claim, height); err != nil {',
        '''started := time.Now()
    err = workpolicy.VerifyClaim(application.config, claim, height)
    elapsed := time.Since(started).Nanoseconds()
    j:=application.phase
    application.calls[j]++
    application.nanos[j]+=elapsed
    if err != nil {
        application.failures[j]++''')
    once('application.staged = nil\n\treturn &abci.ResponseCommit{}, nil',
         '''application.staged = nil
    metrics,_:=json.Marshal(map[string]any{"height":application.state.Height,"claims":len(application.state.AcceptedIDs),
        "calls":application.calls,"ns":application.nanos,"failures":application.failures})
    fmt.Fprintln(os.Stderr,"VERIFYCOUNTS",string(metrics))
    return &abci.ResponseCommit{}, nil''')
    return source
def run(args):
    root=args.workspace.resolve()
    must('onedrive' not in str(root).lower(),'use a local build directory outside the synced paper')
    go=shutil.which(args.go) or str(Path(args.go).resolve())
    env=os.environ.copy()
    env.update(GOTOOLCHAIN='local',GOENV='off',GOWORK='off',CGO_ENABLED='0',GOFLAGS='-buildvcs=false',GOMAXPROCS='2')
    def call(*cmd,cwd=root,capture=False):
        a=[str(x) for x in cmd]
        r=subprocess.run(a,cwd=cwd,env=env,stdout=subprocess.PIPE if capture else None,check=True)
        if capture:return r.stdout.decode('utf8')
    src=root/'code/cometbft_integration'
    eng=root/'external/cometbft-v0.39.3'
    bins=root/'bin'
    out=root/'diag-bin'
    must(not out.exists() and not (root/'code/verify-app').exists(),'use a clean destination')
    if args.diagnostic_only:
        must(src.exists() and bins.exists() and eng.exists(),'prepare normal binaries first')
    else:root.mkdir(parents=True,exist_ok=False)
    version=call(go,'version',capture=True).strip()
    must('go1.26.5' in version,'use Go 1.26.5')
    must(h(args.archive)=='d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f','release pin')
    with zipfile.ZipFile(args.archive) as z:
        prefix='experiments/code/cometbft_integration/'
        for item in z.namelist():
            if not item.startswith(prefix):continue
            name=item[len(prefix):]
            if not re.fullmatch(r'(?:app|workpolicy|cmd/accuchain-app|cmd/policytool)/[\w.-]+\.go|go\.(sum|mod)|UPSTREAM\.json|patches/0001-committed-round0-scheduler\.patch',name):continue
            dest=src/name
            if args.diagnostic_only:must(dest.read_bytes()==z.read(item),'source diff '+name)
            else:
                dest.parent.mkdir(parents=True,exist_ok=True)
                dest.write_bytes(z.read(item))
    pin=json.loads((src/'UPSTREAM.json').read_text(encoding='utf-8-sig'))
    must(pin['tag']==TAG and pin['commit']==COMMIT and h(src/pin['patch'])==pin['patch_sha256'].lower(),'upstream pin')
    if not args.diagnostic_only:
        meta=json.loads(call(go,'mod','download','-json',MODULE+'@'+TAG,capture=True))
        must(meta['Sum']==SUM,'module checksum')
        orig=Path(meta['Dir'])
        eng.parent.mkdir(parents=True)
        shutil.copytree(orig,eng,copy_function=shutil.copyfile)
        patch=root/'normalized.patch'
        patch.write_bytes((src/pin['patch']).read_bytes().replace(b'\r\n',b'\n'))
        must(h(patch)=='153837a18bb94631f866a79ba96818d6617f9eaec93d72056bd2a83595548951','LF patch')
        call('git','apply','--check',patch,cwd=eng)
        call('git','apply',patch,cwd=eng)
        bins.mkdir()
        ld='-X github.com/cometbft/cometbft/version.TMGitCommitHash='+COMMIT
        for folder,binary in [(orig,'native'),(eng,'revised')]:
            call(go,'build','-mod=readonly','-trimpath','-ldflags',ld,'-o',bins/(binary+'.exe'),'./cmd/cometbft',cwd=folder)
        call(go,'test','-mod=readonly','./state','-run','^TestAccuChain','-count=1','-v',cwd=eng)
        call(go,'test','-mod=readonly','./app','./workpolicy','-count=1','-v',cwd=src)
        folder=src/'cmd/control'
        folder.mkdir()
        shutil.copyfile(HERE/'control.go',folder/'main.go')
        call(Path(go).with_name('gofmt.exe'),'-w',folder/'main.go')
        for binary in ['accuchain-app','policytool','control']:
            call(go,'build','-mod=readonly','-trimpath','-o',bins/(binary+'.exe'),'./cmd/'+binary,cwd=src)
    # Independent arm for timing. The original app, controls and engine are untouched.
    copy=root/'code/verify-app'
    shutil.copytree(src,copy)
    file=copy/'app/application.go'
    file.write_text(abci(file.read_text(encoding='utf8')),encoding='utf8',newline='\n')
    call(Path(go).with_name('gofmt.exe'),'-w',file)
    call(go,'test','-mod=readonly','./app','./workpolicy','-count=1',cwd=copy)
    out.mkdir()
    for binary in ['native.exe','revised.exe','policytool.exe','control.exe']:shutil.copyfile(bins/binary,out/binary)
    call(go,'build','-mod=readonly','-trimpath','-o',out/'accuchain-app.exe','./cmd/accuchain-app',cwd=copy)
    must(h(out/'accuchain-app.exe')!=h(bins/'accuchain-app.exe'),'instrumented build')
    print(json.dumps(dict(version=version,tag=TAG,commit=COMMIT,module_checksum=SUM,
        app_source_sha256=h(file),binaries={str(f.relative_to(root)).replace('\\','/'):h(f)
        for d in (bins,out) for f in sorted(d.glob('*.exe'))})))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('workspace',type=Path)
    p.add_argument('--go',default='go')
    p.add_argument('--archive',type=Path,default=ARCHIVE)
    p.add_argument('--diagnostic-only',action='store_true')
    run(p.parse_args())
