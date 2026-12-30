"""Prepare typeset rows directly from the 18 recorded omission trials."""
import json, csv, argparse, io
from pathlib import Path
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
import report
def fmt(x,digits=2):
 if x is None:return r'\textemdash{}'
 v=Decimal(str(x)).quantize(Decimal('0.1')**digits,rounding=ROUND_HALF_UP)
 return format(v,f',.{digits}f')
def end(cols):
 return ' & '.join(map(str,cols))+r'\\'
def render(groups):
 rows=report.flat(groups)
 main=[];supp=[];facts={}
 for rate in (128,512):
  arms={arm:[r for r in rows if r['offer']==rate and r['rule']==arm]for arm in ('Stock','Carousel','Work')}
  facts[rate]={}
  if rate==512:main.append(r'\addlinespace[2pt]')
  for arm,series in arms.items():
   if len(series)!=3:raise RuntimeError('expected three fresh fixtures per rate')
   def med(k):
    vals=[o[k] for o in series]
    return median(vals) if None not in vals else None
   def percent(t):
    return 100*t['injection_within2']/t['injection_planned']
   rates=[20/t['period_seconds'] for t in series if t['period_seconds']]
   br=median(rates) if len(rates)==3 else None
   p=median([percent(t)for t in series])
   out=[rate,arm,med('drops'),med('rounds'),fmt(br,3),fmt(med('injection_p99_ms')/1000),fmt(p)]
   main.append(end(out))
   facts[rate][arm]=dict(rate=br,delay=med('injection_p99_ms')/1000,deadline=p,omitted=med('drops'),extra=med('rounds'),
     times=[o['period_seconds']for o in series],drops=[o['drops']for o in series],retries=[o['rounds']for o in series],
     divergence=[o['divergent_rounds']for o in series],within=[o['injection_within2']for o in series],
     seen=[o['injection_seen']for o in series],full=[o['period_fully_loaded']for o in series])
  for i in range(3):
   if supp:supp.append(r'\addlinespace[2pt]')
   for j,arm in enumerate(arms):
    t=arms[arm][i]
    tag=('L'if rate==128 else 'H')+str(i+1) if not j else ''
    out=[tag,arm,t['drops'],t['rounds'],fmt(t['period_seconds']),fmt(t['injection_p99_ms']/1000),fmt(t['injection_seen'],0),fmt(t['injection_within2'],0)]
    supp.append(end(out))
 return {'main-rows.tex':'\n'.join(main)+'\n','supplement-rows.tex':'\n'.join(supp)+'\n',
         'measures.json':json.dumps(facts,indent=2)+'\n'}
def main():
 p=argparse.ArgumentParser()
 p.add_argument('--out',type=Path)
 a=p.parse_args()
 d=Path(__file__).resolve().parent
 values=render(report.load(d/'evidence.json'))
 for name,s in values.items():
  if (d/'results'/name).read_text('utf8')!=s:raise ValueError('published values differ in '+name)
  if a.out:
   a.out.mkdir(exist_ok=True,parents=True)
   (a.out/name).write_text(s,encoding='utf8',newline='\n')
  if name.endswith('.tex'):print(s,end='')
if __name__=='__main__':main()
