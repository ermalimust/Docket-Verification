"""Additional regional scheduling controls. Does not alter the primary campaign."""
from pathlib import Path
import argparse
import sys

# Each line describes a fresh set of nodes and signed inputs. Bits specify
# 1024 first, RR first at 768, RR first at 1024. All eight combinations
# occur once. Each half separately balances each binary choice.
ORDERS = (
    (0,0,0), (1,1,0), (1,0,1), (0,1,1),
    (1,0,0), (0,1,0), (0,0,1), (1,1,1),
)
BATCHES = ('rrfirst','rrsecond')

def order(label):
    from measure import trial
    offset = 4 * BATCHES.index(label)
    groups = []
    for i in range(offset,offset+4):
        high, left, right = ORDERS[i]
        cells = []
        for rate in ((1024,768) if high else (768,1024)):
            rrfirst = left if rate == 768 else right
            for mode in (('rr','work') if rrfirst else ('work','rr')):
                cells.append(trial(n=4, rate=rate, arm='T', mode=mode,
                                   profile='mixed', seconds=32, rep=i+1, period=20,
                                   budget=3, trace=False, verbose=False,
                                   tag=mode+str(rate)))
        groups.append(cells)
    return groups

if __name__ == '__main__':
    here = Path(__file__).resolve().parent
    if (here.parent/'harness').is_dir():
        sys.path.insert(0, str(here.parent/'harness'))
    from measure import suite
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('bins',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--inventory',type=Path,required=True)
    p.add_argument('--cfg',type=Path,required=True)
    p.add_argument('--label',choices=BATCHES,required=True)
    a=p.parse_args()
    suite(a.bins.resolve(),a.inventory,a.cfg,a.output.resolve(),order(a.label),a.label)

