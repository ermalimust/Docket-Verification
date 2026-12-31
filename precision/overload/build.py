"""Only the sender's input bounds change. Both engines, keys and applications are pinned."""
from pathlib import Path
import sys,os,json,shutil,hashlib,subprocess
D=Path(__file__).resolve().parent
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
def build(tree,dest,osname):
 p=tree/(osname+'-amd64')
 expected=json.loads((D.parent/'release.json').read_bytes())['expected'][p.name]
 base=json.loads((p/'build.json').read_bytes())
 if base!=expected:raise ValueError('rebuild required')
 src=(D.parent/'sender.go').read_text(encoding='utf8')
 updated=src.replace('rate <= 4096','rate <= 16384').replace('rate*secs <= 131072','rate*secs <= 196608')
 if updated!=(D/'sender.go').read_text(encoding='utf8'):raise ValueError('sender scope')
 suffix='.exe' if osname=='windows' else ''
 dest.mkdir(exist_ok=True,parents=True)
 files={}
 for prog in ['app','regulator','keys','native','control']:
  n=prog+suffix
  if sha(p/n)!=base['files'][n]:raise ValueError(n)
  shutil.copyfile(p/n,dest/n);(dest/n).chmod(0o700);files[n]=sha(dest/n)
 env=dict(os.environ,CGO_ENABLED='0',GOENV='off',GOTOOLCHAIN='local',GOWORK='off',GOFLAGS='-buildvcs=false',GOAMD64='v1',GOARCH='amd64',GOMAXPROCS='4',GOOS=osname)
 n='sender'+suffix
 subprocess.run(['go','build','-mod=readonly','-trimpath','-o',str(dest/n),str(D/'sender.go')],env=env,check=True,cwd=tree/'tree/code/cometbft_integration')
 files[n]=sha(dest/n)
 data=dict(platform=base['platform'],files=files)
 (dest/'build.json').write_text(json.dumps(data,indent=2)+'\n',encoding='utf8',newline='\n')
 if (D/'protocol.json').exists() and data!=json.loads((D/'protocol.json').read_bytes())['binaries'][osname]:raise ValueError('mismatch')
 print('Verified',osname)
if __name__=='__main__':build(Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),sys.argv[3])
