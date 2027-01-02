from pathlib import Path
import hashlib,json,sys
from check4 import replay
from checksparse import sparse
here=Path(__file__).resolve().parent
if not __debug__ or len(sys.argv)>2:raise SystemExit("Run python -B replay.py [NATIVE_AUDIT_DIRECTORY] without -O")
for line in (here/'SHA256SUMS').read_text().splitlines():
    digest,name=line.split('  ',1)
    p=(here/name).resolve()
    assert p.is_relative_to(here) and hashlib.sha256(p.read_bytes()).hexdigest()==digest,name
aud=Path(sys.argv[1]).resolve() if len(sys.argv)>1 else None
fr=replay(here/'local4',aud)
sp=sparse(here/'sparse',aud)
for data,name in ((fr,'four'),(sp,'sparse')):
    expected=json.loads((here/'expected'/(name+'.json')).read_bytes())
    for x,y in ([(data,expected)] if name=='sparse' else [(data[k],expected[k])for k in expected]):
        if aud is None:y['native']=None
        assert x==y,(x,y)
for k,item in fr.items():print(k,item['omissions'],'misses',item['active_seconds'],'seconds')
print('Sparse. Heights 1, 21, 41',sp['weights'])
print('Native audit. 455 commits verified' if aud else 'Python replay passed. Native audit not selected.')
