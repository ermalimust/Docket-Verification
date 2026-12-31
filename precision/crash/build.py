"""Build Carousel and a startup-only test signer for disposable test networks.
First run the original precision/rebuild.py as documented in ../README.md.
"""
from pathlib import Path
import json, os, shutil, subprocess, hashlib, argparse, tempfile
HERE=Path(__file__).resolve().parent
VER="github.com/cometbft/cometbft@v0.39.3"
BASE="h1:UegHXskZNomsijmm29nL5NkeXtnzkme6fg+q1hPQnEI="
SOURCE="f3e271613b995463dbca96cee5c1f3c6fdc85efda3edc1aeb7d358b64602af31"
FLAGS="-X github.com/cometbft/cometbft/version.TMGitCommitHash=49b82838fcca442b2445f76605c101609ed04130"
def sha(file):
 with open(file,'rb') as s:return hashlib.file_digest(s,'sha256').hexdigest()
def patch(src):
 if sha(src/'consensus/state.go')!=SOURCE:raise ValueError("unexpected version")
 f=src/'consensus/state.go'
 x=f.read_text(encoding='utf8')
 for a,b in [
  ('type State struct {','type State struct {\n\tcarouselLab carouselState'),
  ('\t// Setup new round','\tvalidators = validators.Copy()\n\tvalidators.Proposer = cs.carouselChoice(height, round, validators)\n\n\t// Setup new round'),
  ('pubKey := cs.Validators.GetProposer().PubKey','pubKey := cs.carouselChoice(proposal.Height, proposal.Round, cs.Validators).PubKey')]:
  if x.count(a)!=1:raise ValueError("unexpected source")
  x=x.replace(a,b)
 f.write_text(x,encoding='utf8',newline='\n')
 for name in ('carousel.go','carousel_test.go'):shutil.copyfile(HERE.parent/'carousel'/name,src/'consensus'/name)
def build(src,stock,out,system,test):
 ext='.exe' if system=='windows' else ''
 opts=dict(os.environ,GOWORK='off',GOENV='off',GOTOOLCHAIN='local',CGO_ENABLED='0',GOARCH='amd64',GOAMD64='v1',GOFLAGS='-buildvcs=false')
 if test:
  subprocess.run(['go','test','-mod=readonly','-p','4','-run','^TestCarousel','-count=1','./consensus'],check=True,cwd=src,env=opts)
 for name,target,cwd in [('carousel','./cmd/cometbft',src),('signlab',str(HERE/'warmup.go'),stock)]:
  subprocess.run(['go','build','-mod=readonly','-p','4','-trimpath','-ldflags',FLAGS,'-o',str(out/(name+ext)),target],cwd=cwd,check=True,env=opts|dict(GOOS=system))
 files={k+ext:sha(out/(k+ext)) for k in ['native','regulator','control','app','sender','keys','signlab','carousel']}
 (out/'build.json').write_text(json.dumps(dict(platform=system+'-amd64',files=files),indent=2)+'\n',encoding='utf8',newline='\n')
 return files
def main():
 a=argparse.ArgumentParser()
 a.add_argument('base',type=Path,help='directory of the original precision executables')
 a.add_argument('out',type=Path,help='new directory')
 a.add_argument('--target',choices=('linux','windows'),default='linux')
 args=a.parse_args()
 base=args.base.resolve();out=args.out.resolve()
 if out.exists():raise FileExistsError(out)
 m=json.loads(subprocess.check_output(['go','mod','download','-json',VER],env=dict(os.environ,GOWORK='off')))
 if m['Sum']!=BASE:raise ValueError("wrong CometBFT module")
 stock=Path(m['Dir'])
 out.mkdir(parents=True)
 for b in ('native','regulator','control','app','sender','keys'):
  f=b+('.exe' if args.target=='windows' else '')
  shutil.copyfile(base/f,out/f)
  (out/f).chmod(0o700)
 with tempfile.TemporaryDirectory() as root:
  src=Path(root)/'carousel'
  shutil.copytree(stock,src,copy_function=shutil.copyfile)
  patch(src)
  print(json.dumps(build(src,stock,out,args.target,True),indent=2))
if __name__=='__main__':main()
