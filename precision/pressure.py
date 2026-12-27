"""Additional local input-pressure comparison. No remote access."""
from pathlib import Path
import argparse,sys

def order(label):
    from measure import trial
    if label!='pressure':raise ValueError('unknown order')
    # Adjacent triplets with the same input prefix in each group.
    seq=[(rate,t) for rate,names in [(512,'PAT'),(2048,'TPA'),(1024,'ATP'),(4096,'PAT')]for t in names]
    names={'P':'stock','A':'app','T':'work'}
    return [[trial(n=4,rate=rate,seconds=24,arm=t,case='clean',trace=False,
              tag=names[t]+str(rate),rep=rep)for rate,t in items]
            for rep,items in enumerate((seq,seq[::-1]),1)]

if __name__=='__main__':
    sys.path.insert(0,str(Path(__file__).resolve().parent/'harness'))
    from measure import suite
    p=argparse.ArgumentParser()
    p.add_argument('bin',type=Path)
    p.add_argument('output',type=Path)
    args=p.parse_args()
    suite(args.bin.resolve(),None,None,args.output.resolve(),order('pressure'),'pressure')

