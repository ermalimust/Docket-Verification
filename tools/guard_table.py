"""Render the follow-up only after checking all 30 triples."""
from decimal import Decimal, ROUND_HALF_UP
from statistics import median
from pathlib import Path
import csv
root=Path(__file__).resolve().parents[1]
def read(stem):
    with (root/'evidence/tables'/(stem+'.csv')).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def fmt(v,n=2,scale=1,signed=False):
    x=(Decimal(str(v))/Decimal(scale)).quantize(Decimal(1).scaleb(-n),rounding=ROUND_HALF_UP)
    return format(x,('+' if signed else '')+'.'+str(n)+'f')
def build():
    s=read('triple_summary');rows=read('triple_runs')
    assert len(s)==15 and len(rows)==90 and all(t['repetitions']=='6' for t in s)
    diff=read('triple_differences')
    assert len(diff)==30 and len({v['id'] for v in diff})==30
    metrics=[
      ('historical','elapsed_ms','2,000 heights (s)',1000),
      ('empty','rate','Empty (blocks/s)',1),
      ('filled','rate','Full (claims/s)',1),
      ('rate100','p99_ms','100/s, p99 (s)',1000),
      ('rate200','p99_ms','200/s, p99 (s)',1000),
      ('rate200','cohort4_p99','200/s, last p99 (s)',1000)]
    a=[]
    for k,field,title,scale in metrics:
        values=[]
        for arm in ['old','new','guard']:
            r,=[t for t in s if t['workload']==k and t['arm']==arm]
            vals=[float(v[field]) for v in rows if v['workload']==k and v['arm']==arm]
            assert len(vals)==6 and float(r[field+'_median'])==median(vals)
            values.append(fmt(median(vals),scale=scale))
        deltas=[float(v['guard_vs_new_'+field+'_percent']) for v in diff if v['workload']==k]
        assert len(deltas)==6
        spread='$'+fmt(median(deltas),1,signed=True)+r'\, ['+fmt(min(deltas),1,signed=True)+','+fmt(max(deltas),1,signed=True)+']$'
        a.append(' & '.join([title,*values,spread])+r'\\')
    tex=r"""\begin{table}[!t]
\centering
\revB{guardTable}
\caption{Independent follow-up. O is original, R the first
repair and G the event guard. Medians over six triples.
$\Delta$ is $100(G/R-1)$ within triples, median and range.
Last p99 covers arrivals scheduled in seconds 24--32.}
\label{tab:followup}
\scriptsize
\setlength{\tabcolsep}{2.55pt}
\begin{tabular}{@{}lrrrc@{}}
\toprule
Measure & O & R & G & $\Delta$ (\%)\\
\midrule
"""+'\n'.join(a)+r"""
\bottomrule
\end{tabular}
\revE
\end{table}
"""
    (root/'paper/followup.tex').write_text(tex,encoding='utf8',newline='\n')
    print('\n'.join(a))
if __name__=='__main__':build()
