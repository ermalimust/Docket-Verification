"""Write the paper's numeric tables from the auditable per-trial summaries."""
from pathlib import Path
import json,csv,statistics as st
root=Path(__file__).resolve().parents[1]
ev=root/'evidence'
def read(file):
    with (ev/'tables'/file).open(encoding='utf-8-sig') as stream:return list(csv.DictReader(stream))
def f(v,d=1):
    return f"{float(v):.{d}f}".rstrip('0').rstrip('.') if v!='' else '--'
def write(file,s):
    (root/'paper'/file).write_text(s.strip()+'\n',encoding='utf8')
def short():
    s=r"""
\begin{table*}[t]
\centering
\revB{pairedTable}
\caption{New matched seven-validator experiment in milliseconds.
Each row uses 20 pairs. Original and revised refer to the two
storage implementations on the same test host. The difference
is the median of the within-pair differences (revised minus original).}
\label{tab:paired}
\footnotesize
\setlength{\tabcolsep}{4.5pt}
\begin{tabular}{@{}lllrrrrrr@{}}
\toprule
Links & Observation & Rule & Original p50 & Revised p50 & Original p95 & Revised p95 & Difference & 95\% interval\\
\midrule
"""
    a=read('short.csv')
    for net,label in [('LAN','Local'),('WAN_EMULATED','Delayed')]:
        for m,c,state in [('h1','HEALTHY','Height 1'),('h2','HEALTHY','Height 2'),('h2','TOP_SILENT','Height 2, silence')]:
            for b in ['B0','B4']:
                [r]=[x for x in a if x['campaign']=='main' and x['network']==net and x['strategy'][:2]==b and x['scenario']==c and x['metric']==m]
                assert int(r['paired'])==20
                values=[f(r[k]) for k in ['old_median','new_median','old_p95','new_p95','diff_median','paired_ci_low','paired_ci_high']]
                s+=' & '.join([label,state,b]+values[:5]+['$['+', '.join(values[5:])+']$'])+r'\\'+'\n'
    s+=r"""\bottomrule
\end{tabular}
\revE
\end{table*}

\revB{pairedDetails}
For Table~\ref{tab:paired} we take the middle (fourth)
replica timer at each height, use ordinary sample medians and
nearest-rank p95 across runs, and resample pairs 2,000 times
within each row. The displayed interval uses the 2.5 and
97.5 percentiles of the resampled median differences. With 20
pairs these intervals summarize the sensitivity to the observed
cases. The intervals do not account for other machines, operating
system scheduling, or the changed observation boundary.
\revE"""
    write('short-matrix.tex',s)

def sustained():
    a=read('sustained.csv')
    lookup={(x['campaign'],x['strategy'][:2],x['network'],int(x['n']),int(x['batch']),x['metric']):x for x in a}
    assert len(a)==len(lookup)
    def value(keys,name):
        x=lookup[keys+(name,)]
        assert int(x['paired'])==3
        return x
    def both(keys,name,d=1):
        x=value(keys,name)
        return [f(x[a+'_median'],d) for a in ('old','new')]
    def pct(keys,name):
        return '$'+f(value(keys,name)['pct_median'],1)+r'\%$'
    s=r"""
\begin{table*}[t]
\centering
\revB{tailTable}
\caption{Matched runs of the signed prototype. O and R are the original and revised
storage paths. Entries are medians of three runs. Time is measured in
milliseconds. $\Delta$ is the median within-pair percentage change in rate.
All rows include the same number of measured heights in both arms.}
\label{tab:replication}
\footnotesize
\renewcommand{\arraystretch}{1.04}
\setlength{\tabcolsep}{5.4pt}
\begin{tabular}{@{}lrrrrrrrrrrrr@{}}
\toprule
& & \multicolumn{5}{c}{Local, 500 heights} && \multicolumn{5}{c}{Delayed, 500 heights}\\
\cmidrule(lr){3-7}\cmidrule(lr){9-13}
Rule & $n$ & \multicolumn{3}{c}{Blocks/s} & \multicolumn{2}{c}{p99} && \multicolumn{3}{c}{Blocks/s} & \multicolumn{2}{c}{p99}\\
& & O & R & $\Delta$ & O & R && O & R & $\Delta$ & O & R\\
\midrule
"""
    for j,b in enumerate(['B0','B4']):
        if j:s+=r'\addlinespace[3pt]'+'\n'
        for n in [4,7,10,13,16]:
            items=[b if n==4 else '',str(n)]
            for net in ['LAN','WAN_EMULATED']:
                keys=('tail',b,net,n,0)
                if net!='LAN':items.append('')
                items+=both(keys,'blocks_per_s',2)+[pct(keys,'blocks_per_s')]+both(keys,'p99')
            s+=' & '.join(items)+r'\\'+'\n'
    s+=r"""\bottomrule
\end{tabular}

\smallskip
\begin{tabular}{@{}rrrrrrr@{}}
\toprule
\multicolumn{7}{c}{B4, local, $n=7$, 300 heights}\\
\midrule
$\beta$ & \multicolumn{3}{c}{Claims/s} & \multicolumn{2}{c}{p99} & Log\\
& O & R & $\Delta$ & O & R & MB\\
\midrule
"""
    for k in (1,2,4,8,16,32):
        keys=('curve','B4','LAN',7,k)
        mb=float(value(keys,'bytesJournal')['new_median'])/(7*1e6)
        s+=' & '.join([str(k)]+both(keys,'work_admissions_per_s',2)+[pct(keys,'work_admissions_per_s')]+both(keys,'p99')+[f'{mb:.2f}'])+r'\\'+'\n'
    s+=r"""\bottomrule
\end{tabular}
\hspace{1.3em}
\begin{tabular}{@{}lrrrrrrr@{}}
\toprule
\multicolumn{8}{c}{Local, empty blocks, 5,000 heights}\\
\midrule
Rule & $n$ & \multicolumn{2}{c}{p50} & \multicolumn{2}{c}{p99} & \multicolumn{2}{c}{p99.9}\\
& & O & R & O & R & O & R\\
\midrule
"""
    for b in ['B0','B4']:
        for n in (4,7,16):
            keys=('deeptail',b,'LAN',n,0)
            s+=' & '.join([b if n==4 else '',str(n)]+sum((both(keys,m) for m in ('p50','p99','p999')),[]))+r'\\'+'\n'
    s+=r"""\bottomrule
\end{tabular}
\revE
\end{table*}

\revB{replication}
Table~\ref{tab:replication} reports block rates for empty blocks
and admission rates for full batches. Log size is the new decision
journal after 320 blocks, averaged across replicas within a run,
in decimal megabytes. With 32 claims per block each replica stored
about 8.56~MB of decisions in addition to a 1.52~MB state image.
The observation timers include blocking local storage in the
revised implementation. With three runs, percentage changes use
the median of the three paired ratios, which need not equal the
ratio of the two medians.
\revE
\input{trial-accounting.tex}"""
    write('tail-matrix.tex',s)

if __name__=='__main__':
    short();sustained()
