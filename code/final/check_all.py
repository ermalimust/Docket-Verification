"""Offline end-to-end checks for S8. No original zip, live RPC or private keys.
Reconstruct state and timing from traces. Optional --node replays L and G.
Use --build /path/to/local/root/t to add native CometBFT block, vote and
proposal verification plus the origin overlay using the pinned Go checkout.
"""
from pathlib import Path
import sys,subprocess,hashlib,argparse,json,tempfile,os
here=Path(__file__).resolve().parent
code=here.parent
ev=code.parent/'evidence'
R=ev/'recovery3'
def read(f):return json.loads(f.read_bytes())
def check(b,k):
    if not b:raise ValueError(k)
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def run(*args,what='',raw=False):
    p=subprocess.run(list(map(str,args)),capture_output=True)
    if p.returncode:
        sys.stderr.buffer.write(p.stderr[-3500:]);raise RuntimeError(what or str(args[0]))
    if raw:return json.loads(p.stdout)
    print(what or Path(args[3]).name,'OK',flush=True)
def python(script,*args,what):
    run(sys.executable,'-B','-X','utf8',script,*args,what=what)
def prior(build):
    native=['--native',build/'bin/audit.exe']if build else []
    prev={'initial':(108,104),'corrected':(108,108),'strict':(18,12),'catchup':(12,12),'gap-pilot':(8,6),
          'matrix-interim':(132,130),'cohort-interim':(6,4),'cohort-pilot':(2,2),'rolling-interim':(6,5),
          'collision':(6,2),'timer-pilot':(6,6)}
    for name,(planned,passed)in prev.items():
        d=R/name
        s=read(d/'summary.json')
        check((s['planned'],s['completed'])==(planned,passed),name)
        python(code/'recovery3/audit.py',d,*native,what='prior / '+name)
        if (d/'paths.json').exists():python(code/'recovery3/paths.py',d,what='accounting / '+name)
def validators(build):
    frozen=read(R/'freeze.json')
    for k,v in read(code/'comet/source.json')['files'].items():check(sha(code/'comet/inputs'/k)==v,'input '+k)
    base=read(R/'rebuilt.json')
    check(all(base[k]for k in ('pinned_sources_match','base_binaries_match','T_binaries_match','tests')),'pinned reconstruction')
    native=['--native',build/'bin/audit.exe'] if build else []
    python(here/'recovery.py',*native,what='frozen T / recovery, locks and accounting')
    if build:
        check(read(build/'manifest.json')==frozen['build'],'test manifest')
        with tempfile.TemporaryDirectory(prefix='docket-saved-')as d:
            out=Path(d)/'origin.json'
            python(here/'origin.py',build,R/'final',R/'freeze.json','--save',out,what='T origin checks on saved signed fixtures')
            check(read(out)==read(R/'origin.json'),'origin results')
def speed(build):
    native=['--native',build/'blocks.exe'] if build else []
    rebuilt=read(R/'rebuilt.json')
    empty=ev/'final/before-input'
    check(read(empty/'plan.json')['design']=='pilot'and not(empty/'runs.ndjson').exists(),'setup chronology')
    early=ev/'final/before-collection'
    if early.exists():
        logs=list(map(json.loads,(early/'runs.ndjson').read_bytes().splitlines()))
        check(len(logs)==10 and len([z for z in logs if z['status']=='ok'])==9 and logs[-1]['arm']=='T'and logs[-1]['rate']==1024 and logs[-1]['status']=='failed','early collector')
        check(read(early/'plan.json')['order'][:len(logs)]==[[z['rep'],z['rate'],z['arm'],z['seconds']] for z in logs],'archived schedule')
        for z in logs:
            check(sha(early/'input-1.json.gz')==z['fixture'],'early fixture')
            if z['status']=='ok':check(sha(early/z['file'])==z['sha256'],'early trial')
        python(here/'replay.py',early,*native,what='early collection / nine retained observations')
    first=ev/'final/long-initial'
    python(here/'first_long.py',first,what='initial 24-second series / attempts, omissions, clock and coverage')
    python(here/'replay.py',first,*native,what='initial 24-second series / every complete observation')
    check(read(first/'tables.json')['complete']==read(first/'native.json')['runs']==read(first/'replay.json')['runs'],'first series')
    python(here/'postread.py','audit',ev/'final/long',what='repeated 24-second series / completed sender traces')
    import gzip,base64
    epochs=set()
    for name in ('main','long-initial','long'):
        d=ev/'final'/name
        plan=read(d/'plan.json')
        check(plan['binary']==read(ev/'final/main/plan.json')['binary'] and plan['sender']==rebuilt['sender'],'same frozen arms')
        for inp in sorted(d.glob('input-*.json.gz')):
            chain=json.loads(base64.b64decode(json.loads(gzip.decompress(inp.read_bytes()))['genesis']))['chain_id']
            check(chain not in epochs,'reused trial epoch')
            epochs.add(chain)
    for name in ('pilot','main','long'):
        d=ev/'final'/name
        pl=read(d/'plan.json')
        check(pl['design']==name and pl['sender']==rebuilt['sender'],'sender and design')
        python(here/'evaluate.py',d,R/'freeze.json',what=name+' / timing, window and pairing')
        python(here/'replay.py',d,*native,what=name+' / claims and application state')
        v=read(d/'replay.json');g=read(d/'native.json')
        check((g['runs'],g['blocks'])==(v['runs'],v['blocks']) and g['commit_signatures']>=3*v['blocks'],'commit totals')
    python(here/'report.py',what='both windows / attempt accounting and paired comparisons')
    for name in ('probe','count'):
        d=ev/'final'/name
        check(read(d/'plan.json')['phase']==name,'diagnostic phase')
        python(here/'visits.py','audit',d,what=name+' / ABCI application visits')
        python(here/'replay.py',d,*native,what=name+' / diagnostic workload replay')
        v=read(d/'replay.json');g=read(d/'native.json')
        check((g['runs'],g['blocks'])==(v['runs'],v['blocks']) and g['commit_signatures']>=3*v['blocks'],'diagnostic commit totals')
def local(node):
    if node:
        for t,f,k in [('locked/verify','locked/witnesses','summary'),('locked/verify_split','locked/split','split'),
                     ('region/verify_cell','region/G','G'),('region/verify_cell','region/L','L')]:
            obs=run('node',code/(t+'.mjs'),ev/(f+'.json.gz'),what=f,raw=True)
            check(obs==read((ev/f).parent/(k+'.json')),f)
            print('Node /',f,'OK',flush=True)
    python(here/'first_local.py',ev/'final/local-initial',*(['--node'] if node else []),what='initial G and L attempts')
    python(here/'gl_post.py','audit',ev/'final/local',*(['--node'] if node else []),what='G and L windows and stopping records')
    ids=set()
    import gzip
    for d in ('local-initial','local'):
        for p in (ev/'final'/d).glob('*.json.gz'):
            genesis=json.loads(gzip.decompress(p.read_bytes()))['genesis']['state_root']
            check(genesis not in ids,'duplicate local trial identity')
            ids.add(genesis)
    check(len(ids)==16,'prototype trace count')
def main(a):
    if a.only in ('all','prior'):prior(a.build)
    if a.only in ('all','recovery'):validators(a.build)
    if a.only in ('all','speed'):speed(a.build)
    if a.only in ('all','local'):local(a.node)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--only',choices=['all','prior','recovery','speed','local'],default='all')
    p.add_argument('--node',action='store_true')
    p.add_argument('--build',type=Path)
    main(p.parse_args())
