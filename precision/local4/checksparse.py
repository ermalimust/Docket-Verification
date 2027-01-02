"""Verify a partial bonus and two consecutive settlements, including the 41st proposal."""
from check4 import Path,sys,json,v
def sparse(folder,audit):
    assert __debug__
    job,=v.lines(folder/'runs.ndjson')
    p=folder/'input-1.json.gz';t=folder/job['file']
    assert job['fixture']==v.digest(p) and job['status']=='ok' and v.digest(t)==job['sha256']
    args=v.fixture(p);a,g,ids,pairs,who=args
    assert len(ids)==4 and who==[min(ids)]
    x=v.read(t);c=x['cell']
    assert [c[p] for p in ['case','n','budget','period','rate','seconds','mode']]==['sparse',4,3,20,1,1,'work']
    assert all(g['Point']=='freeze' for plan in x['meta']['plan']for g in plan)
    assert len(v.sender(a,x))==1
    tr=v.schedule(*args,x);v.trace(g,ids,x,tr)
    assert len(tr)==41 and all(y['round']==0 for y in tr)
    h,=[y['h'] for y in tr if y['num']];assert 6<h<=20
    assert all(y['weights']==([48,16,16,16] if 21<=y['h']<=40 else [16]*4)for y in tr)
    for b in (20,40):
        data=json.loads(v.U(x['Blocks'][b-1]['Event']))
        assert all(u['priority']==0 and u['work']==0 for u in data['validators']) and data['total']==1
    return dict(claim_height=h,weights={str(s):tr[s-1]['weights'] for s in (1,21,41)},native=v.native_trace(a,g,x,audit) if audit is not None else None)
if __name__=='__main__':print(json.dumps(sparse(Path(sys.argv[1]),Path(sys.argv[2])),indent=2))

