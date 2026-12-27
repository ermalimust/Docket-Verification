"""Finite regression check for the propagation corollary, independent of TLC.

Three correct voters. A lock or a stored relay consists of a round and
a value. None means no lock or no stored relay. A round may have at most
one nonempty certified value. Release and retention choices overapproximate
native executions. This does not test that network dissemination occurs.
"""
from itertools import product
from pathlib import Path
import json, argparse

def compatible(cache,locks):
    return all(lock is None or
               (cache is not None and (lock[1]==cache[1] or lock[0]<cache[0]))
               for lock in locks)

def maximum(cache,locks):
    highest=max((x[0] for x in locks if x is not None),default=-1)
    return highest<0 or cache is not None and cache[0]>=highest

def check():
    values=(None,0,1,2)
    counts=dict(initial=0,compatible=0,steps=0,retained_older_same=0,
                mandatory_installs=0,optional_installs=0)
    for history in product(values,repeat=3):
        pairs=(None,)+tuple((i,v) for i,v in enumerate(history) if v is not None)
        for locks in product(pairs,repeat=3):
            for cache in pairs:
                ready=compatible(cache,locks)
                if maximum(cache,locks):
                    counts['initial']+=1
                    if not ready:raise ValueError('initial incompatibility')
                if not ready:continue
                counts['compatible']+=1
                for value in values:
                    proof=None if value is None else (3,value)
                    possibilities=[list(dict.fromkeys([old,None,proof])) for old in locks]
                    for after in product(*possibilities):
                        new=proof is not None and proof in after
                        required=new and (cache is None or value!=cache[1])
                        choices=(proof,) if required else ((cache,) if proof is None else (cache,proof))
                        for choice in choices:
                            if not compatible(choice,after):raise ValueError('induction step')
                            counts['steps']+=1
                            if new and choice==cache:
                                if choice is None or maximum(choice,after):raise ValueError('relock')
                                counts['retained_older_same']+=1
                            if proof is not None and choice==proof:
                                counts['mandatory_installs' if required else 'optional_installs']+=1
    return counts

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--verify',type=Path)
    opt=p.parse_args()
    found=check()
    if opt.verify and json.loads(opt.verify.read_bytes())!=found:
        raise ValueError('counts changed')
    print(json.dumps(found,indent=2))

