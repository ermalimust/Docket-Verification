"""Execute the standalone test overlay. No signing key, network or fixture
mutation on disk. T binaries and production sources must match the freeze.
"""
from pathlib import Path
import argparse,os,subprocess,hashlib,tempfile,gzip,json,re
here=Path(__file__).resolve().parent
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def check(t,s):
    if not t:raise ValueError(s)
def run(test,folder,freeze,dest):
    root=test.resolve()
    src=root/'external/cometbft-v0.39.3'
    build=json.loads(freeze.read_bytes())['build']
    def guard():
        for p,d in build['sources'].items():check(sha(root/p)==d,p)
        for p,d in build['binaries'].items():check(sha(root/'bin'/p)==d,p)
    guard()
    logs=[]
    spec=here/'origin_test.go'
    for fixture in sorted(folder.glob('4_lock-conflict_*.json.gz')):
        x=json.loads(gzip.decompress(fixture.read_bytes()))
        at=[e for r in x['events']for e in r if e['h']==5]
        votes=[e['data']for e in at if e['event']=='signed' and e['r']==0 and e['data']['type']==1 and e['data']['block_id']['hash']]
        envelope=[next(e['data']for e in at if e['event']=='envelope' and e['r']==r)for r in (0,2)]
        payload=dict(Genesis=x['genesis'],Rules=x['rules'],Block=x['blocks'][4]['block'],Votes=votes,Envelopes=envelope)
        with tempfile.TemporaryDirectory(dir=root,prefix='ot-')as w:
            base=Path(w).resolve();data=base/'case.json';overlay=base/'overlay.json'
            data.write_text(json.dumps(payload))
            overlay.write_text(json.dumps({'Replace':{str(src/'consensus/docket_saved_origin_test.go'):str(spec)}}))
            env={k:v for k,v in os.environ.items() if not k.upper().startswith('DOCKET_')}
            env.update(ORIGIN_CASE=str(data),GOTOOLCHAIN='local',GOWORK='off',GOENV='off',CGO_ENABLED='0',GOFLAGS='-buildvcs=false',GOMAXPROCS='2')
            p=subprocess.run(['go','test','-mod=readonly','-overlay='+str(overlay),'-count=1','-v','-run','^TestDocketSavedOrigin$','./consensus'],cwd=src,env=env,capture_output=True)
            if p.returncode:raise RuntimeError((p.stderr+p.stdout).decode(errors='replace')[-1800:])
            cases=re.findall(r'--- PASS: TestDocketSavedOrigin/([a-z-]+) ',p.stdout.decode())
            check(len(set(cases))==9,'subtests')
            logs.append(dict(name=fixture.name,sha256=sha(fixture),passed=cases))
    guard()
    check(len(logs)>0,'missing saved case')
    d=dict(test_sha256=sha(spec),traces=logs)
    if dest:dest.write_text(json.dumps(d,indent=2)+'\n',encoding='utf8')
    print('origin',len(logs),'traces x',len(cases),'checks')
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('test',type=Path);p.add_argument('folder',type=Path)
    p.add_argument('freeze',type=Path);p.add_argument('--save',type=Path)
    a=p.parse_args();run(a.test,a.folder,a.freeze,a.save)
