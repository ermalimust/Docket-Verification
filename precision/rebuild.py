"""Build the period implementation from the historical release and a pinned diff.
Use a new short, nonsynced path outside the repository. Requires Go 1.26.5,
Python 3.11+ and Git. No proprietary binaries or signing keys."""
from pathlib import Path
import os,sys,shutil,platform,subprocess,json,hashlib,argparse
D=Path(__file__).resolve().parent
KIT=D.parent/'regional/kit'
def check(x,m):
 if not x:raise ValueError(m)
def read(p):return json.loads(p.read_bytes())
def digest(b):return hashlib.sha256(b).hexdigest()
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def build(dst,old=None):
 spec=read(D/'release.json')
 check(sha(D/'period.patch')==spec['patch'],'patch identity')
 for k,h in spec['instruments'].items():check(sha(D/k)==h,k)
 for k,h in spec['components'].items():
  if not k.startswith('bin/'):check(sha(D/'harness'/k)==h,k)
 check(sha(D/'analysis-plan.md')==spec['analysis']['files']['analysis-plan.md'],'analysis plan')
 check(digest(json.dumps(spec['components'],sort_keys=True,separators=(',',':')).encode())==spec['deployment'],'release identity')
 host=platform.system().lower()+'-amd64'
 check(host in ('linux-amd64','windows-amd64') and platform.machine().lower() in ('x86_64','amd64'),'tested platform')
 env=dict(os.environ,GOWORK='off',GOENV='off',GOTOOLCHAIN='local',CGO_ENABLED='0',GOFLAGS='-buildvcs=false',GOMAXPROCS='4',GOARCH='amd64',GOAMD64='v1')
 env.pop('GOOS',None)
 root=dst.resolve()
 check(not root.is_relative_to(D.parent) and 'onedrive' not in str(root).lower(),'use new path outside repo and sync folders')
 root.mkdir(parents=True,exist_ok=False)
 def call(*args,cwd=root,ev=env,cap=False):
  return subprocess.run(list(map(str,args)),cwd=cwd,env=ev,check=True,stdout=subprocess.PIPE if cap else None).stdout
 check(b'go1.26.5 ' in call('go','version',cap=True),'Go toolchain')
 ref=read(KIT/'evidence/recovery3/freeze.json')
 if old is None:
  orig=root/'base'
  call(sys.executable,'-B',KIT/'code/final/rebuild.py',orig,'--compile-only')
 else:orig=old.resolve()
 for k,h in ref['build']['sources'].items():check(sha(orig/'t'/k)==h,'base '+k)
 stock=json.loads(call('go','mod','download','-json','github.com/cometbft/cometbft@v0.39.3',cap=True))
 check(stock['Sum']=='h1:UegHXskZNomsijmm29nL5NkeXtnzkme6fg+q1hPQnEI=','stock version')
 tree=root/'tree';engine='external/cometbft-v0.39.3';app='code/cometbft_integration'
 for folder in (engine,app):shutil.copytree(orig/'t'/folder,tree/folder,copy_function=shutil.copyfile)
 for k,h in spec['before_lf'].items():
  p=tree/k;raw=p.read_bytes().replace(b'\r\n',b'\n')
  check(digest(raw)==h,'legacy source '+k)
  if p.read_bytes()!=raw:p.write_bytes(raw)
 for flag in (['--check'],[]):call('git','-c','core.autocrlf=false','apply','--whitespace=nowarn',*flag,D/'period.patch',cwd=tree)
 for k,h in spec['after'].items():check(sha(tree/k)==h,'period source '+k)
 T=tree/engine;A=tree/app
 call('go','test','-mod=readonly','-count=1','./docket','./consensus','-run','TestPeriod|TestRoundPeriod|TestCreation',cwd=T)
 call('go','test','-mod=readonly','-count=1','./app','./workpolicy',cwd=A)
 call(sys.executable,'-B',D/'cutover.py',tree)
 ldStock='-X github.com/cometbft/cometbft/version.TMGitCommitHash=49b82838fcca442b2445f76605c101609ed04130'
 ldNode='-X github.com/cometbft/cometbft/docket.Profile=T'
 roles={'native':(Path(stock['Dir']),'./cmd/cometbft',ldStock),'control':(orig/app,'./cmd/control',''),
     'policytool':(orig/app,'./cmd/policytool',''),'regulator':(T,'./cmd/cometbft',ldNode),
     'app':(A,'./cmd/accuchain-app',''),'keys':(T,'./cmd/docket-keys',''),'audit':(T,'./cmd/docket-audit',''),
     'blocks':(T,D/'blocks.go',''),'sender':(T,D/'sender.go','')}
 for sysname in sorted({host,'linux-amd64'}):
  folder=root/sysname;folder.mkdir();files={}
  for name,(work,src,ld) in roles.items():
   p=folder/(name+('.exe' if sysname.startswith('win')else ''))
   call('go','build','-mod=readonly','-trimpath',*(['-ldflags',ld] if ld else []),'-o',p,src,cwd=work,ev=dict(env,GOOS=sysname.split('-')[0]))
   files[p.name]=sha(p)
   check(files[p.name]==spec['expected'][sysname]['files'][p.name],'unexpected binary '+p.name)
  out=dict(platform=sysname,files=files)
  check(out==spec['expected'][sysname],sysname)
  (folder/'build.json').write_text(json.dumps(out,indent=2)+'\n',encoding='utf8',newline='\n')
  print(sysname,len(files),'binary digests match',flush=True)
 deploy=root/'bin';deploy.mkdir()
 items={k[4:]:v for k,v in sorted(spec['components'].items()) if k.startswith('bin/') and k!='bin/build.json'}
 # The production label names only the six roles staged in the lab.
 order=['native','control','app','regulator','keys','sender']
 for name in order:shutil.copyfile(root/'linux-amd64'/name,deploy/name);(deploy/name).chmod(0o700)
 (deploy/'build.json').write_bytes((json.dumps(dict(platform='linux-amd64',files={name:items[name]for name in order}),indent=2)+'\n').encode())
 for k,h in spec['components'].items():
  if k.startswith('bin/'):check(sha(root/k)==h,'deployment '+k)
 print('All deployed components match',spec['deployment'])
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('dest',type=Path);p.add_argument('--existing',type=Path,help='optional verified historical build root with t/ sources')
 a=p.parse_args();build(a.dest,a.existing)

