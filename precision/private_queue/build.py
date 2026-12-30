"""Rebuild only the two application adapters. Both consensus engines are pinned."""
import hashlib, sys, json, os, shutil, subprocess
from pathlib import Path
D=Path(__file__).resolve().parent
def digest(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def build(work,out,system):
 src=work/'tree/code/cometbft_integration'
 p=work/(system+'-amd64')
 base=json.loads((p/'build.json').read_bytes())
 ext='.exe' if system=='windows' else ''
 out.mkdir(exist_ok=True,parents=True)
 files={}
 for prog in ('native','regulator','keys'):
  n=prog+ext
  if digest(p/n)!=base['files'][n]:raise ValueError(n)
  shutil.copyfile(p/n,out/n);(out/n).chmod(0o700)
  files[n]=digest(out/n)
 env=dict(os.environ,CGO_ENABLED='0',GOENV='off',GOTOOLCHAIN='local',GOWORK='off',GOFLAGS='-buildvcs=false',GOAMD64='v1',GOARCH='amd64',GOMAXPROCS='4',GOOS=system)
 for prog in ('app','control'):
  n=prog+ext
  subprocess.run(['go','build','-mod=readonly','-trimpath','-o',str(out/n),str(D/(prog+'.go'))],check=True,cwd=src,env=env)
  files[n]=digest(out/n)
 b=dict(platform=base['platform'],files=files)
 (out/'build.json').write_text(json.dumps(b,indent=2)+'\n',encoding='utf8',newline='\n')
 if (D/'protocol.json').exists() and b!=json.loads((D/'protocol.json').read_bytes())['binaries'][system]:
  raise ValueError('rebuild mismatch')
 print('OK',system,len(files))
if __name__=='__main__':build(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),sys.argv[3])
