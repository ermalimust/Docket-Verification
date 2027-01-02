"""Independent replay at the root of the pinned public tree. See README."""
from pathlib import Path
import sys,json
sys.path.insert(0,str(Path(__file__).resolve().parent/'precision'))
import verify as v
from quiet import ideal
def replay(folder,audit,partial=False):
    if not __debug__: raise ValueError('Run without -O')
    trials=v.lines(folder/'runs.ndjson');plan=v.read(folder/'plan.json')
    f=folder/'input-1.json.gz';fhash=v.digest(f)
    args=v.fixture(f);a,g,ids,pairs,who=args
    assert len(ids)==4 and len(set(ids))==4 and set(who)=={min(ids)}
    expected=[('c2','work',2,19),('c3','work',3,20),('flat','flat',3,7)]
    if not partial:
        assert len(trials)==3 and v.read(folder/'verified.json')['captured']==3
    results={}
    for k,(job,(tag,mode,c,cost))in enumerate(zip(trials,expected)):
        path=folder/job['file']
        assert job['fixture']==fhash and job['status']=='ok' and v.digest(path)==job['sha256']
        x=v.read(path);cond=x['cell'];m=x['meta']
        assert cond==plan['plan'][0][k]==job['cell']
        assert [cond[p] for p in ['tag','mode','budget','period','n','rate','seconds','arm','case','trace']]==[tag,mode,c,20,4,128,120,'T','quiet',True]
        assert m['timeouts']==plan['timeouts'] and m['timeouts']['timeout_propose']=='3s'
        seen=v.sender(a,x);history=v.schedule(*args,x)
        v.trace(g,ids,x,history)
        assert len(seen)==job['observed'] and len(history)==job['blocks']
        W=[16*(1+c) if mode=='work' else 16,16,16,16]
        word=ideal(W,blocks=20,k=1)
        target=history[20:40];assert len(target)==20
        checked=[];drops=[];voting=set()
        for rank,log in enumerate(m['events']):
            member=ids[rank];gates=m['plan'][rank]
            assert [(e['Height'],e['Round'])for e in gates if e['Point']=='silent' and e['Action']=='drop']==([(h,r)for h in range(21,41)for r in range(4)] if member==min(ids) else [])
            for e in log:
                if e['event']=='silent':
                    assert e['data']==member==min(ids)
                    drops.append((e['h'],e['r']))
                if member==min(ids) and e['event']=='signed' and e['data']['type']==2 and 21<=e['h']<=40:
                    if e['data']['block_id']['hash']==x['Blocks'][e['h']-1]['Hash']:voting.add(e['h'])
        for b,w in zip(target,word):
            observed=[sorted(ids).index(i) for i in b['turns']]
            assert b['weights']==W and observed==w and b['round']==b['born']==len(w)-1
            checked.append(''.join(str(i+1)for i in observed))
        assert sorted(drops)==[(h,0) for h,w in enumerate(word,21) if len(w)==2]
        assert cost==len(drops) and len(voting)==20
        assert 0<history[19]['us']<history[39]['us']<=120000000
        native=v.native_trace(a,g,x,audit) if audit is not None else None
        results[tag]=dict(weights=W,active_seconds=(history[39]['us']-history[19]['us'])/1e6,omissions=len(drops),precommitted=len(voting),words=checked,blocks=len(history),read=len(seen),claims_before=history[20]['prior'],native=native)
    return results
if __name__=='__main__':
    print(json.dumps(replay(Path(sys.argv[1]),Path(sys.argv[2]),'partial' in sys.argv),indent=1))
