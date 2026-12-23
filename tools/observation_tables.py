"""Typeset the two signed-client tables and live verification counts.
Uses only audited summaries in evidence/tables. No network or dependencies.
Run from a disposable copy after tools/check_results.py and check_clients.py.
"""
import csv,json
from pathlib import Path
from decimal import Decimal,ROUND_HALF_UP
root=Path(__file__).resolve().parents[1]
ev=root/'evidence';paper=root/'paper'
def number(n,d=2):
    if n in (None,''):return '--'
    t=format(Decimal(str(n)).quantize(Decimal(1).scaleb(-d),rounding=ROUND_HALF_UP),',.'+str(d)+'f')
    return ('$'+t+'$') if t.startswith('-') else t
def rows(name):
    with (ev/'tables'/(name+'.csv')).open(encoding='utf-8-sig',newline='') as f:return list(csv.DictReader(f))
def write(file,s):
    paper.mkdir(parents=True,exist_ok=True)
    (paper/file).write_text(s.strip()+'\n',encoding='utf8',newline='\n')
def tabrow(vals):
    return ' & '.join(map(str,vals))+r'\\'
def verification():
    v=rows('verification')
    u=[json.loads(k) for k in (ev/'verification/summary.ndjson').read_text().splitlines()]
    steps=['mempool','prepare','proposal','finalize']
    assert len(u)==24 and len(v)==8 and sum(x['sent'] for x in u)==4992
    assert all(not x['failures_'+k] for x in u for k in steps)
    assert all(sum(x['calls_'+k] for k in steps)==(x['calls_per_item_replica'] or 0)*4*x['sent'] for x in u)
    a=[]
    for x in v:
        if x['rate']=='0':continue
        n=4*8*int(x['rate'])
        a.append(tabrow([x['rate'],x['arm'],*[number(float(x['calls_'+k])/n,2) for k in steps],
                   number(x['calls_per_item_replica'],3),number(x['mean_ms_per_replica'],2)]))
    write('verification-cost.tex',r"""
\revB{liveCost}
\emph{Repeated verification.}
We repeated A and D with counters and a timer around each call
to \texttt{VerifyClaim}. The 24 executions use the same load
design as the main comparison. We read cumulative counters at the
last height common to all four validators, including follow-up
time. For each execution we divided the sum of calls by four
times the number of inputs and the sum of elapsed times by four.
Table~\ref{tab:verification} gives the medians of three runs.
The six empty-input runs had zero calls. No check failed.
Pool, Prep., Prop.\ and Final denote \texttt{CheckTx},
\texttt{PrepareProposal}, \texttt{ProcessProposal} and
\texttt{FinalizeBlock}. Pool includes rechecks. The proposer
both filters transactions and computes a candidate state.
Timing covers the verification routine under instrumentation.
It excludes time in the rest of each callback and does not
measure end-to-end cost or process CPU usage.
\revE
\begin{table}[t]
\centering
\revB{verifyTable}
\caption{Calls per input per replica in four callbacks and in
total. The last column is cumulative elapsed verification time
per replica. Columns are summarized independently.}
\label{tab:verification}
\footnotesize
\setlength{\tabcolsep}{2.9pt}
\begin{tabular}{@{}rlrrrrrr@{}}
\toprule
In/s & Arm & Pool & Prep. & Prop. & Final & Total & ms\\
\midrule
"""+'\n'.join(a)+r"""
\bottomrule
\end{tabular}
\revE
\end{table}""")

def clients():
    records=rows('clients')
    a=[];b=[]
    assert all(int(x['final'])==int(x['ack'])==int(x['common_accepted'])==int(x['items']) for x in records)
    assert all(int(x['round_changes'])==0 and int(x['delivery_exceptions'])==0 for x in records)
    assert all(float(x['p99_diff'])>0 for x in rows('client_pairs'))
    for rate in [10,25,50,100,200,400]:
        o,r=[next(x for x in records if x['arm']==arm and int(x['rate'])==rate) for arm in ('old','new')]
        assert o['runs']==r['runs']=='5' and int(o['items'])==int(r['items'])==40*rate
        def two(k,d):return [number(x[k],d) for x in (o,r)]
        for z,k in [(o,'O'),(r,'R')]:
            a.append(tabrow([rate if k=='O' else '',k,*[number(z[t],0) for t in ('items','by_target','by_deadline','final')],
                     number(z['observed_rate_median']),*[number(z['p'+str(q)+'_median'],1) for q in (50,95,99)],
                     number(z['lag_max_max'],1)]))
        b.append(tabrow([rate,*two('observed_rate_median',2),number(o['new_minus_old_observed_rate_median']),*two('p99_median',0)]))
    write('observations.tex',r"""
\revcolor
\subsection{Client observations on the signed prototype}
\color{black}
\revMajor{clientDesign}
We ran 30 additional pairs with seven validators, local links,
B4 and a maximum of 16 claims per block. We shuffled the six
rates within each repetition and alternated the arm order
within a rate. Each pair used the same test identities and
unique, pre-signed unit claims. Each arm started from genesis.
After all replicas reached at least height five, an open-loop
client targeted evenly spaced dispatches for eight seconds.
Claim $i$, starting at zero, went to member $1+(i\bmod 7)$,
crediting the next member cyclically. The client did not wait
for one reply before sending the next item.

The client polled $v_1$ for newly accepted identifiers, waiting
10~ms after each poll. A read-only extension to the observation
interface returned each identifier and height. The same clock
timed actual dispatch and the first reply showing inclusion.
We allowed up to 30 additional seconds. Rates count observations
by eight seconds divided by eight. We derived nearest-rank
percentiles from observed requests in each run, including
follow-up. The client timer includes polling delay. A successful
submission alone does not show inclusion.

We matched the recorded common prefix across replicas and checked
the terminal snapshots. On $v_1$ we also checked the observed
identifiers against the final accepted set. In this live test,
matching the inputs does not force two executions to pack claims
in the same order or advance the same number of heights.
\revE

\begin{table*}[t]
\centering
\revB{clientTable}
\caption{Signed prototype with live submissions. O and R denote original and revised storage.
$N$ is the total offered across five runs. Sent and Seen count dispatches and observed
inclusions by 8~s. End includes follow-up. Rate and observed latency percentiles are medians
of five run summaries. Lag is the largest dispatch delay relative to target over all five runs.}
\label{tab:client}
\footnotesize
\setlength{\tabcolsep}{5.4pt}
\begin{tabular}{@{}rlrrrrrrrrr@{}}
\toprule
Target/s & Arm & $N$ & Sent & Seen & End & Rate/s & p50 (ms) & p95 (ms) & p99 (ms) & Lag (ms)\\
\midrule
"""+'\n'.join(a)+r"""
\bottomrule
\end{tabular}
\revE
\end{table*}

\revB{clientCaveats}
All 31,400 requests per arm were acknowledged, observed by
the end of follow-up and accounted for on the common prefix
(Table~\ref{tab:client}). All commit observations were in round
zero. Nine original and 13 revised dispatches occurred after
eight seconds. At 10/s each run had 80 items and its p99 was
the sample maximum. Through 200/s, we observed each request
within one second of dispatch. At 400/s, only 3,318 of 16,000
original and 2,940 of 16,000 revised requests met that threshold.
At five seconds the counts were 12,915 and 11,738. The median
paired p99 increase at 400/s was 1.250~s, with a range of
0.099--1.723~s. The five paired rate changes ranged from
$-21.125$ to $-2.75$/s. These short runs measure backlog and
its eventual clearance on this host. They do not establish
a sustainable rate.
\revE""")
    write('client-results.tex',r"""
\revMajor{clientMain}
We also timed ordinary requests from dispatch to first
observed inclusion. Seven local validators ran B4 with at
most 16 claims per block. We sent each claim to one validator
and polled $v_1$. In all 30 pairs the revised arm had a higher
p99 (Table~\ref{tab:clientmain}). At 200/s the median p99 rose
from 482 to 586~ms. At 400/s it rose from 7.09 to 8.34~s.
Of 16,000 inputs at 400/s, the client observed 9,452 original
and 9,043 revised inclusions by the cutoff. All were observed
within the additional 30~s. Supplement~S5.3 gives dispatch
counts and the distribution of waiting times.
\revE

\begin{table}[t]
\centering
\revB{clientResults}
\caption{Client-observed inclusions within eight seconds and
p99 delay including follow-up. Medians of five runs, original
(O) and revised (R). $\Delta$ is the median of the paired
differences (R minus O) in observations per second.}
\label{tab:clientmain}
\footnotesize
\setlength{\tabcolsep}{4.7pt}
\begin{tabular}{@{}rrrrrr@{}}
\toprule
&\multicolumn{3}{c}{Observed/s}&\multicolumn{2}{c}{p99 (ms)}\\
\cmidrule(lr){2-4}\cmidrule(lr){5-6}
Target/s & O & R & $\Delta$ & O & R\\
\midrule
"""+'\n'.join(b)+r"""
\bottomrule
\end{tabular}
\revE
\end{table}""")
if __name__=='__main__':verification();clients()
