"""Illustrate why ordinary upper quota does not carry over to temporary exclusions."""
from math import ceil

def schedule(failed):
    weights=(4,1,1,1)
    W=sum(weights)
    state=[0]*4
    count=[0]*4
    candidates=range(len(weights))
    excluded=set()
    order=[]
    for step in range(1,15):
        state=[p+a for p,a in zip(state,weights)]
        winner=max((k for k in candidates if k not in excluded), key=lambda k:state[k])
        order.append(winner)
        state[winner]-=W
        count[winner]+=1
        if winner==failed:
            excluded.add(winner)
        else:
            excluded.clear()
        assert all(p==step*a-W*t for p,a,t in zip(state,weights,count))
        if failed is None:
            assert all(t<=ceil(step*a/W) for t,a in zip(count,weights))
    return order,count

if __name__=="__main__":
    healthy,hcount=schedule(None)
    charged,ccount=schedule(0)
    print('ordinary',healthy,hcount)
    print('excluded',charged,ccount)
    assert hcount==[8,2,2,2] and ccount==[7,3,2,2]
    assert ccount[1] > ceil(len(charged)/7)
    assert ccount[1] <= (1+3)*14/7+3/4
