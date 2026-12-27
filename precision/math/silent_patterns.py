"""Closed-form examples for systematic omission with fixed address ties.
The paths here use zero priorities at a period boundary. An integer in each
word is a member rank from 1 to n. The last digit is the block creator.
"""
def check(n,first,silent,steps,pref,repeat,delta):
    weights=[first]+[1]*(n-1)
    z=[0]*n
    log=[]
    def height():
        path=[]
        while True:
            z[:]=[a+b for a,b in zip(z,weights)]
            winner=min((i for i in range(n) if i not in path),key=lambda i:(-z[i],i))
            path.append(winner)
            z[winner]-=sum(weights)
            if winner>=silent:break
        log.append(''.join(str(u+1)for u in path))
    for _ in pref:height()
    assert log==pref
    before=z[:]
    for _ in range(steps):
        for _ in repeat:height()
        assert log[-len(repeat):]==repeat
        assert z==[a+b for a,b in zip(before,delta)]
        before=z[:]
    row=log[:20]
    return sum(len(w)-1 for w in row),sum(len(w)>1 for w in row),sum(len(w)==3 for w in row)
if __name__=='__main__':
    assert check(7,4,2,820,['123','14','5','16','7'],['123','14','15','16','7'],[0]*7)==(19,15,4)
    assert check(7,1,2,820,[],['123','4','5','6','7'],[0]*7)==(8,4,4)
    assert check(4,4,1,1366,[],['12','13','14'],[3,-1,-1,-1])==(20,20,0)
    assert check(4,1,1,1366,[],['12','3','4'],[0]*4)==(7,7,0)
    print('Silent favorites. Failed turns, affected heights, two-failure heights over 20 commits')
    print('Seven members  Work 19 15 4, Flat 8 4 4')
    print('Four members   Work 20 20 0, Flat 7 7 0')

