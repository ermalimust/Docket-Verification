"""Supplementary matched native-rate trials. Calls the frozen suite unchanged."""
from pathlib import Path
import sys

def order(label):
    from measure import trial
    if label not in ('curve','curveplus'):
        raise ValueError('unknown study')
    base=[(128,'P'),(128,'T'),(768,'T'),(768,'P'),(256,'P'),(256,'T'),(1024,'T'),(1024,'P')]
    first=1
    if label=='curveplus':
        first=3
        base=base[4:]+base[:4]
    return [[trial(rate=r,arm=arm,trace=False,seconds=32,rep=rep,
                    tag=('stock' if arm=='P' else 'work')+str(r))
             for r,arm in row] for rep,row in enumerate((base,base[::-1]),first)]

if __name__=='__main__':
    # Run either from the deployed directory (drivers next to this
    # script), or from the public directory (drivers under harness/).
    q=Path(__file__).resolve().parent
    if (q/'harness').is_dir():sys.path.insert(0,str(q/'harness'))
    from measure import suite
    import argparse
    p=argparse.ArgumentParser()
    p.add_argument('bins',type=Path)
    p.add_argument('output',type=Path)
    p.add_argument('--inventory',type=Path,required=True)
    p.add_argument('--cfg',type=Path,required=True)
    p.add_argument('--label',choices=('curve','curveplus'),required=True)
    a=p.parse_args()
    suite(a.bins.resolve(),a.inventory,a.cfg,a.output.resolve(),order(a.label),a.label)

