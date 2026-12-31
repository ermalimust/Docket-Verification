"""Build the verifier and check the frozen binaries for a reviewer."""
import argparse, json, os, platform, shutil, subprocess, sys
from pathlib import Path
import build
HOME=Path(__file__).resolve().parent
def require(b,m):
 if not b:raise ValueError(m)
def run(root):
 target=platform.system().lower()
 require(target in ('linux','windows') and platform.machine().lower()in ('x86_64','amd64'),'expected amd64 Linux or Windows')
 suffix='.exe' if target=='windows' else ''
 p=json.loads((HOME/'protocol.json').read_bytes())
 v=p['binaries'][target]
 base=root/v['platform']
 checkdir=root/'checks'
 require(not checkdir.exists(),'use a new output directory for the verifiers')
 opts=dict(os.environ,GOWORK='off',GOENV='off',GOTOOLCHAIN='local',CGO_ENABLED='0',GOARCH='amd64',GOAMD64='v1',GOFLAGS='-buildvcs=false')
 opts.pop('GOOS',None)
 require('go1.26.5 'in subprocess.check_output(['go','version'],text=True,env=opts),'Go 1.26.5')
 spec=json.loads((HOME.parent/'release.json').read_bytes())
 for name in ('blocks','audit'):
  f=name+suffix
  require(build.sha(base/f)==spec['expected'][v['platform']]['files'][f],f)
 for system in sorted({target,'linux'}):
  group=p['binaries'][system]
  out=root/('crash-'+group['platform'])
  cmd=[sys.executable,'-B',HOME/'build.py',root/group['platform'],out,'--target',system]
  subprocess.run(cmd,env=opts,check=True)
  require(json.loads((out/'build.json').read_bytes())==group,'frozen executable hashes')
 m=json.loads(subprocess.check_output(['go','mod','download','-json',build.VER],env=opts))
 require(m['Sum']==build.BASE,'module identity')
 checkdir.mkdir()
 for name in ('blocks','audit'):shutil.copy2(base/(name+suffix),checkdir/(name+suffix))
 subprocess.run(['go','build','-mod=readonly','-trimpath','-o',checkdir/('sidecheck'+suffix),HOME.parent/'carousel/sidecheck.go'],cwd=m['Dir'],check=True,env=opts)
 print('Verified the frozen binaries and built the replay tools in',checkdir)
if __name__=='__main__':
 a=argparse.ArgumentParser()
 a.add_argument('root',type=Path,help='fresh output of precision/rebuild.py')
 run(a.parse_args().root.resolve())
