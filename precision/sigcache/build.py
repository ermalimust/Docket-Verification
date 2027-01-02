"""Rebuild from the verified Docket precision tree and overload binaries. Never writes there."""
from pathlib import Path
import hashlib,json,subprocess as sp,shutil,os,sys,tempfile
root=Path(__file__).resolve().parent
def digest(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def require(ok,why):
 if not ok:raise ValueError(why)
def build(repo,tree,out,platform):
 env=dict(os.environ,CGO_ENABLED='0',GOENV='off',GOTOOLCHAIN='local',GOWORK='off',GOFLAGS='-buildvcs=false',GOAMD64='v1',GOARCH='amd64',GOMAXPROCS='4')
 require(platform in ('linux','windows') and not out.exists(),'choose a fresh output directory')
 cfg=json.loads((root/'protocol.json').read_bytes())
 base=repo/'precision/overload'
 require(all(digest(base/k)==v for k,v in json.loads((root/'base.json').read_bytes())['overload'].items()),'wrong base version')
 with tempfile.TemporaryDirectory()as t:
  d=Path(t)
  for rel in ['code/cometbft_integration','external/cometbft-v0.39.3']:
   shutil.copytree(tree/'tree'/rel,d/rel)
  go=d/'code/cometbft_integration'
  for k,h in cfg['source'].items():
   p=go/k;new=root/'overlay'/k
   if new.is_file():shutil.copyfile(new,p)
   require(digest(p)==h,'unexpected source '+k)
  sp.run(['go','test','-mod=readonly','-count=1','./app','./workpolicy'],env=env,cwd=go,check=True)
  out0=d/'bin'
  sp.run([sys.executable,'-B',str(base/'build.py'),str(tree),str(out0),platform],env=env,check=True)
  app='app.exe' if platform=='windows' else 'app'
  sp.run(['go','build','-mod=readonly','-trimpath','-o',str(out0/app),'./cmd/accuchain-app'],env=dict(env,GOOS=platform),check=True,cwd=go)
  spec=cfg['binaries'][platform]
  for name,h in spec['files'].items():
   require(digest(out0/name)==h,'binary mismatch '+name)
  (out0/'build.json').write_text(json.dumps(spec,indent=2)+'\n',encoding='utf8',newline='\n')
  if platform=='linux':require(digest(out0/'build.json')==cfg['components']['bin/build.json'],'build metadata')
  shutil.copytree(out0,out)
 print('Rebuilt and verified',platform)
if __name__=='__main__':
 if len(sys.argv)!=5:raise SystemExit('python build.py REPOSITORY PRECISION_BUILD NEW_DIRECTORY linux|windows')
 build(*(Path(x).resolve()for x in sys.argv[1:4]),sys.argv[4])
