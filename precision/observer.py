"""Post-plan WAL inventory diagnostic. Reproduces a separate test after a capture error.
Use only for logcheck (three regions) or localwal (one Windows host).
The original 114 networks keep their original observer and denominators."""
import argparse,gzip,hashlib,json,re,sys,tempfile
from pathlib import Path
DIR=Path(__file__).resolve().parent
NAMES=('role','fleet','measure','design','fixtures')
def require(v,msg):
    if not v:raise ValueError(msg)
def digest(f):
    with f.open('rb')as b:return hashlib.file_digest(b,'sha256').hexdigest()
def encode(x):
    return json.dumps(x,separators=(',',':')).encode()
def replace(s,a,b):
    require(s.count(a)==1,'driver mismatch')
    return s.replace(a,b)
def prepare(d):
    origin=DIR/'harness' if (DIR/'harness').is_dir() else DIR
    old={};new={}
    for k in NAMES:
        f=origin/(k+'.py')
        old[f.name]=digest(f)
        s=f.read_bytes().decode()
        if k=='role':
            s=replace(s,'  pv=read(folder/',r'''  logs=[]
  for f in sorted((folder/'net/data/cs.wal').iterdir()):
   ok(not f.is_symlink() and f.is_file() and re.fullmatch(r'wal(?:\.[0-9]{3,})?',f.name),'unexpected WAL file')
   logs.append([f.name,f.stat().st_size,digest(f)])
  ok(sum(item[1] for item in logs)>0,'no WAL data')
  pv=read(folder/''')
            s=replace(s,"wal=digest(folder/'net/data/cs.wal/wal')","wal=hashlib.sha256(enc(logs)).hexdigest(),wal_files=logs")
        if k=='design':
            s=replace(s,' from measure import trial',""" from measure import trial
 if label in ('logcheck','localwal'):
  return [[trial(16,'joint',rate=512 if label=='logcheck' else 128,seconds=48,rep=1)]]""")
        dest=d/f.name
        dest.write_bytes(s.encode());new[f.name]=digest(dest)
    require({f for f in old if old[f]!=new[f]}=={'role.py','design.py'},'extension scope')
    return old,new
def inventory(folder):
    info=json.loads((folder/'plan.json').read_bytes())
    label=info['suite']
    require(label in ('localwal','logcheck') and (label=='logcheck')==(info['mode']=='five-host-ssh'),'test identity')
    runs=[json.loads(s)for s in (folder/'runs.ndjson').read_bytes().splitlines()]
    require(len(runs)==1 and runs[0]['cell']['case']=='joint','one diagnostic')
    if runs[0]['status']!='ok':
        print(label,'incomplete, no recovery estimate')
        return
    f=folder/'1-1-joint.json.gz'
    require(digest(f)==runs[0]['sha256'],'trial hash')
    x=json.loads(gzip.decompress(f.read_bytes()))
    c=x['meta']['cuts'];require(len(c)==16,'stop count')
    nohead=rotated=0
    for v in c.values():
        files=v['wal_files']
        names=[r[0]for r in files]
        require(names==sorted(set(names))and sum(r[1]for r in files)>0,'inventory')
        require(all(re.fullmatch(r'wal(?:\.[0-9]{3,})?',name) and type(size)is int and size>=0 and re.fullmatch('[0-9a-f]{64}',h)for name,size,h in files),'descriptor')
        require(hashlib.sha256(encode(files)).hexdigest()==v['wal'],'descriptors digest')
        nohead+=int('wal'not in names)
        rotated+=int(any(n.startswith('wal.')for n in names))
    print(label,'16 stopped, with numbered files',rotated,'without head',nohead)
def main():
    p=argparse.ArgumentParser()
    p.add_argument('first',type=Path);p.add_argument('second',type=Path,nargs='?')
    p.add_argument('--cfg',type=Path);p.add_argument('--inventory',type=Path)
    p.add_argument('--label',choices=['localwal','logcheck'])
    p.add_argument('--record',type=Path);p.add_argument('--compare',type=Path)
    a=p.parse_args()
    if not a.label and not a.second:return inventory(a.first)
    with tempfile.TemporaryDirectory(prefix='logcheck-')as tmp:
        origin,expected=prepare(Path(tmp))
        sys.path.insert(0,tmp)
        import design
        if a.label:
            require((a.label=='logcheck')==bool(a.inventory)==bool(a.cfg),'five hosts or local')
            from measure import suite
            return suite(a.first.resolve(),a.inventory,a.cfg,a.second.resolve(),design.jobs(a.label),a.label)
        import verify
        rec=verify.read(DIR/'release.json')
        require({k:h for k,h in rec['components'].items()if k.endswith('.py')}==origin,'original drivers')
        rec['components'].update(expected)
        inventory(a.first)
        out=verify.campaign(a.first.resolve(),a.second.resolve(),rec)
        if a.compare:require(out==verify.read(a.compare),'trial summary')
        if a.record:
            with a.record.open('xb')as f:f.write(encode(out)+b'\n')
        print('Separate diagnostic',out['native'])
if __name__=='__main__':main()

