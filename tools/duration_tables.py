"""Generate audit-matched tables and a native TikZ chart (standard library only)."""
from observation_tables import rows,number,write,tabrow
import statistics as st
def select(data,rate,arm):
    return next(x for x in data if x['rate']==str(rate) and x['arm']==arm)
def graphic(data):
    a=[r"""\begingroup
\definecolor{tink}{RGB}{37,59,83}
\definecolor{tgray}{RGB}{93,114,135}
\definecolor{tblue}{RGB}{0,100,177}
\definecolor{tpale}{RGB}{208,219,229}
\resizebox{\columnwidth}{!}{%
\begin{tikzpicture}[x=1pt,y=1pt,line cap=round,line join=round,
  every node/.style={text=tink,font=\sffamily\fontsize{7.45}{8.6}\selectfont,inner sep=0pt}]
\draw[tgray,line width=.85pt,dashed] (60,105)--(76,105);
\draw[tgray,fill=white,line width=.85pt] (66,103) rectangle (70,107);
\node[anchor=west] at (80,105){Original};
\draw[tblue,line width=1pt] (132,105)--(148,105);
\fill[tblue] (140,105) circle (2.1pt);
\node[anchor=west] at (152,105){Revised};"""]
    for left,r,unit,tick,top,title in [(20,100,1,200,800,'(a) 100/s, p99 (ms)'),(143,200,1000,3,12,'(b) 200/s, p99 (s)')]:
        a.append(r'\begin{scope}[shift={('+str(left)+',0)}]')
        a.append(r'\node at (48,88) {\textbf{'+title+'}};')
        def y(x):return round(float(x)/unit*77/top,3)
        assert all(y(select(data,r,arm)[f'p99_{t}_max'])<=79 for t in range(1,5) for arm in ['old','new'])
        for v in range(0,top+1,tick):
            z=y(unit*v)
            a.append(rf'\draw[tpale,line width=.5pt] (0,{z})--(96,{z});')
            a.append(rf'\node[anchor=east] at (-3,{z})'+'{'+str(v)+'};')
        a.append(r'\draw[tgray,line width=.58pt] (0,77)--(0,0)--(96,0);')
        for j,x in enumerate([9,35,61,87],1):
            a.append(rf'\node at ({x},-7)'+'{'+str(8*j)+'};')
        for arm,c,off in [('old','tgray',-1.95),('new','tblue',1.95)]:
            v=select(data,r,arm)
            marks=[]
            for j,x in enumerate([9,35,61,87],1):
                lo,m,hi=[y(v[f'p99_{j}_{k}']) for k in ('min','median','max')]
                xx=x+off;marks.append((xx,m))
                a.append(rf'\draw[{c},line width=.65pt] ({xx},{lo})--({xx},{hi}) ({xx-1.6:.2f},{lo})--({xx+1.6:.2f},{lo}) ({xx-1.6:.2f},{hi})--({xx+1.6:.2f},{hi});')
            attr='dashed,' if arm=='old' else ''
            a.append(rf'\draw[{attr}{c},line width=.9pt] '+'--'.join(f'({x},{z})' for x,z in marks)+';')
            for x,z in marks:
                if arm=='old':a.append(rf'\draw[tgray,fill=white,line width=.8pt] ({x-1.8:.2f},{z-1.8:.2f}) rectangle ({x+1.8:.2f},{z+1.8:.2f});')
                else:a.append(rf'\fill[tblue] ({x},{z}) circle (2.05pt);')
        a.append(r'\end{scope}')
    a.append(r"""\node at (125,-19){End of scheduled arrival interval (s)};
\end{tikzpicture}}
\endgroup""")
    write('fig/duration.tex','\n'.join(a))
def longdata():
    data=rows('extended')
    assert len(data)==4 and all(int(x['final'])==int(x['ack'])==int(x['items'])==int(x['common_accepted']) for x in data)
    assert all(x['delivery_exceptions']=='0' for x in data)
    a=[]
    for x in data:
        arm='O' if x['arm']=='old' else 'R'
        a.append(tabrow([x['rate'],arm,*[number(x[k],0) for k in ['items','by_target','by_deadline','at_1s']],
            number(x['observed_rate_median']),number(x['p99_median'],0),*[number(x['p99_'+str(k)+'_median'],0) for k in range(1,5)]]))
    graphic(data)
    write('extended-results.tex',r"""
\revMajor{longLive}
The eight-second window understated waiting under sustained
arrivals. In a separate 32-s test, all 12,800 requests per
version at 100/s were visible within one second of dispatch.
At 200/s only 12,506 of 25,600 original and 10,947 of 25,600
revised requests met this threshold. Grouping by scheduled
arrival (Fig.~\ref{fig:duration}), the median p99 for the first
and last eight seconds rose from 0.54 to 8.80~s in the original
and from 0.58 to 10.58~s in the revised version. Waiting grew
even before the storage change.
\revE

\begin{figure}[t]
\centering
\input{fig/duration.tex}
\revB{durationCaption}
\caption{Client p99 by scheduled dispatch interval in a separate
32-s test. Points give medians and bars span four runs. Each
interval lasts eight seconds. The panels use different time
units. Symbols are offset slightly for visibility.}
\label{fig:duration}
\revE
\end{figure}""")
    write('extended-window.tex',r"""
\revMajor{extendedDesign}
\emph{A longer observation window.}
After observing short delays through 200/s, we extended the
test to 32~s at 100 and 200/s. These are new runs with fresh
inputs and the same driver and sampling interface. We used
four new pairs per rate, twice in each order, with up to 45~s
of follow-up. The design is exploratory. It tests whether the
short-window observations persist. We kept the eight-second
experiments separate.

Table~\ref{tab:extended} groups requests by target dispatch time
in $[0,8)$, $[8,16)$, $[16,24)$ and $[24,32)$ seconds.
Latency always starts at actual dispatch. Each percentile
uses the eventual observations of one cohort within one run.
This avoids dropping late observations of the last cohort.
The four cohorts in one run are dependent. The overall p99
uses the full run before taking the median of the four runs.

Every input was acknowledged and observed by the end of
follow-up and included in the common prefix. The maximum
dispatch lag was 17.89~ms. The latest observation arrived
12.04~s after the 32-s cutoff. All heights committed in round
zero. At 200/s the paired increase in whole-run p99 had median
2.03~s and range 0.76--2.62~s. The median paired change in
observed rate was $-5.92$/s. At 100/s the corresponding
changes were 86~ms and $-0.16$/s.
\revE

\begin{table*}[t]
\centering
\revB{extendedTable}
\caption{Extended local submissions. O and R denote original and revised storage.
Totals across four runs give planned items, dispatches by 32~s, observations by 32~s and items observed
within one second of actual dispatch. Remaining columns are medians of four runs.
The final four columns use scheduled arrival cohorts C1--C4.}
\label{tab:extended}
\footnotesize
\setlength{\tabcolsep}{5pt}
\begin{tabular}{@{}rlrrrrrrrrrr@{}}
\toprule
& &\multicolumn{4}{c}{Totals across runs} & &\multicolumn{5}{c}{Dispatch to observed inclusion, p99 (ms)}\\
\cmidrule(lr){3-6}\cmidrule(lr){8-12}
In/s & Arm & Planned & Sent & Seen & Within 1 s & Seen/s & All & C1 & C2 & C3 & C4\\
\midrule
"""+'\n'.join(a)+r"""
\bottomrule
\end{tabular}
\revE
\end{table*}""")

def component():
    a=[]
    for x in rows('component'):
        a.append(tabrow([number(x['before'],0),number(float(x['image_bytes_median'])/1000,1),
            *[number(x[k+'_median']) for k in ['empty','regular','once','old_image','new_image']]]))
    write('component-cost.tex',r"""
\revcolor
\subsection{Separating history length from credit}
\color{black}
\revMajor{componentDesign}
We held total credit, balances and the scheduling trajectory
fixed while varying how many identifiers had accumulated.
In each of four independently keyed seven-member configurations,
400 successful heights each granted 16 units to a rotating
beneficiary. In each history we split the grant into 1, 4, 8
or 16 distinct signed jobs of equal integer value. Excluding
the two identifier arrays and the state root, all four final
states agreed exactly. Each history length occupied each test
position once across the four repetitions.

On these predecessor states we measured the common application
transition for an empty block and for the same 16 new signed
jobs within each configuration. The implementation copies the
state, verifies its root, checks membership in the identifier
arrays, sorts after each append and computes the next root.
A separate diagnostic retained the immediate membership checks
and appends but sorted each array once at the end of a block.
Membership uses linear search, independent of order. Sorting
before the final digest yields the same ordered arrays.
All 6,400 preparation steps matched byte for byte between the
two routines. Both rejected repeats of an identifier and a
second envelope for the same job within the probe block.
The diagnostic routine was absent from all network experiments.

For the snapshot comparison we wrote the same full post-state
in both versions. O serializes, writes and replaces. R also
flushes and reads the installed file back. These isolated calls
exclude the decision journal, event output, metrics and network.
We checked the bytes outside the timed interval. We balanced
the order of the five routines, discarded ten warm-up cycles
and timed 20 further cycles per state.

Table~\ref{tab:component} separates the two sources of growth.
Even an empty transition rose from 0.93 to 13.61~ms. At 6,400
prior jobs the sort-once control reduced the 16-job transition
by a median 14.0\% within runs. It left copying and root checks
intact. The revised snapshot took 7.82~ms at this history length.
We cannot attribute a fraction of client delay to any one
component from these isolated measurements.
\revE

\begin{table}[t]
\centering
\revB{componentTable}
\caption{History control at height 400. $N$ is the prior number
of jobs. Size is the next image in decimal kB. Other entries
are milliseconds, medians within and then across four runs.
Batch sorts each array once after all 16 appends.}
\label{tab:component}
\footnotesize
\setlength{\tabcolsep}{3.2pt}
\begin{tabular}{@{}rrrrrrr@{}}
\toprule
& & \multicolumn{3}{c}{Transition} & \multicolumn{2}{c}{Snapshot}\\
\cmidrule(lr){3-5}\cmidrule(lr){6-7}
$N$ & kB & Empty & 16 jobs & Batch & O & R\\
\midrule
"""+'\n'.join(a)+r"""
\bottomrule
\end{tabular}
\revE
\end{table}""")
if __name__=='__main__':longdata();component()
