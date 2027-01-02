"""From repository root: python -B silent4.py BIN_DIR OUTPUT_DIR. Local only."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'precision/harness'))
import measure
base=measure.spec
def one(n,kind,perm,ids,h):
    assert (n,kind,h)==(4,'quiet',21)
    plans,order=base(n,'clean',perm,ids,h)
    j=perm.index(0)
    assert ids[j]==min(ids)
    for height in range(21,41):
        for rr in range(4):
            plans[j].append(measure.gate('silent',height,rr,'drop',f'quiet-{height}-{rr}'))
    return plans,order
if __name__=='__main__':
    measure.spec=one
    group=[measure.trial(4,'quiet',mode=mode,seconds=120,trace=True,tag=tag,
        profile='first',rep=1,rate=128,budget=c)
        for tag,mode,c in [('c2','work',2),('c3','work',3),('flat','flat',3)]]
    measure.suite(Path(sys.argv[1]),None,None,Path(sys.argv[2]),[group],'silent4')
