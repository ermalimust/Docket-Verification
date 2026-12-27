"""Check the extremal seven-member example without relying on floating point.
This enumerates attainable lengths for one constructive family, not all histories.
The all-histories upper bound is analytic. No trial results are used.
"""
from fractions import Fraction

def check():
    weights=[4,1,1,1,1,1,1]
    W=sum(weights)
    z=[0]*7
    count=[0]*7
    unavailable=set()
    made=0
    commits=0
    sample=[]
    hits={}
    for s in range(1,4093):
        z=[v+w for v,w in zip(z,weights)]
        chosen=max((i for i in range(7) if i not in unavailable),key=lambda i:(z[i],-i))
        z[chosen]-=W
        count[chosen]+=1
        sample.append(chosen+1)
        if s in {3,5}:
            assert chosen in (2,3)
            unavailable.add(chosen)
        else:
            commits+=1
            made+=int(chosen<2)
            unavailable.clear()
        if s%10==0:
            assert z==[0]*7 and count[:2]==[4*s//10,s//10]
            assert count[2:]==[s//10]*5
        E=s-2
        if E>=10 and E%10==0:
            assert E==commits and not unavailable
            assert sample[-2:]==[1,2]
            assert made==sum(count[:2])==E//2+2
            limit=Fraction(1,2)+Fraction(1,E+2)
            # At exactly E, every outsider gets at least ceil(E/10 - 6/7).
            assert -((-7*E+60)//70)==E//10
            # At E+1, the largest integer satisfying the general inequality is E/2+1.
            assert Fraction((7*(E+1)+20)//14,E+1)<limit
            assert Fraction(made,s)==limit
            hits[E]=(made,s,commits)
    assert sample[:10]==[1,2,3,1,4,5,1,6,7,1]
    assert len(hits)==409 and hits[20]==(12,22,20) and hits[200]==(102,202,200)
    print("Exact share witnesses",len(hits),"cases. Hits, charges, blocks",hits[20],hits[200])

if __name__=="__main__":
    if not __debug__:raise RuntimeError("run without -O")
    check()
