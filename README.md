# Docket verification data and code

Docket schedules proposers from signed work records in a fixed consortium.
This repository contains the test programs, public records and analysis
for the recovery and load experiments. It includes no production configuration.
The laboratory signers and deterministic fixtures are unsuitable for deployment.

## Worker blocks and local checks (VII-I, S13 and S14)

Run from the repository root. Use Python 3.11 or later. The first command
uses the standard library. The second requires the cryptography package.

~~~console
python -B precision/sigcache/creators.py
python -B precision/local4/replay.py
python -B precision/local4/tails.py precision/crash
~~~

The [worker counts](precision/sigcache/README.md) use the 36 matched regional
records. The [four local trials](precision/local4/README.md) provide the sparse
settlement check and Table S18. The third command groups delayed requests
from the separate two-crash trials (S12). The local folder contains
the same 35 files as the standalone S13 archive. No extra data download
is needed. To use the paths in the local guide start in precision/local4
and supply an absolute path for the native verifier directory.

## Reusing verified signatures (VII-D, VII-E and Supplement S14)

Run from the repository root with Python 3.11 or later. These commands
use the standard library and make no network requests.

~~~console
python -B precision/sigcache/table.py
python -B precision/sigcache/audit.py
~~~

The first command prints the rows of Table S19 and the matched effects.
The second checks all 36 timing records against the signed-input manifests
and recomputes the two deadline measures. The [experiment guide](precision/sigcache/README.md)
also covers the Go application overlay, fresh builds, full replay and
per-validator counters. These trials form a separate experiment from the
Work, RR and Stock comparison in Table S16.

## Seven-member schedules and the 32-second request window (S7.2, S12)

From the repository root with Python 3.11+ and no network connection:

~~~console
python -B precision/crash/compare.py
~~~

This prints the calculated block positions, the Carousel spacing bound and
the per-group two-second completion counts for each offer. The
[comparison guide](precision/crash/README.md) defines both clocks and links the JSON output.

## Two validators stop completely (Table V and Supplement Table S17)

Run `python -B precision/crash/report.py` from the repository root. This command checks
the six independent groups of three matched networks, including the process exit records
and five surviving commit signers. It recounts service times and compares both tables
with the saved rows. See [the replay instructions](precision/crash/README.md) to verify
signed claims, votes, proposer choices and blocks or to export the paired differences.
The separate [proposal omission study](precision/carousel/README.md) keeps all seven validators voting.

## Theorem 6: exact limits on coalition blocks

With Python 3.10 or newer, run this command in the repository root.

~~~console
python -B precision/math/theorem6.py
~~~

The [standalone checker](precision/math/theorem6.py) needs only the standard library.
It verifies the attaining schedules, individual failure allowances and strict
integer budget test. The two seven-member examples give **8 and 11 blocks
out of 20** with the same total allowance. See the [derivation and coverage](precision/math/readme.md#theorem-6)
and [expected results](precision/math/theorem6.json). To skip the experiment
archives, download just the script and run it by its local name.

## Two silent proposers among seven validators (Table V and Table S14)

Use Python 3.11+ at the repository root. These commands recount all 18 networks, check the saved outputs and display the rows for both tables.

~~~console
python -B precision/carousel/report.py
python -B precision/carousel/rows.py
~~~

The [replay guide](precision/carousel/README.md) describes how to rebuild the binaries and check signatures and proposer decisions. The [six matched groups](precision/carousel/results/trials.csv) compare stock CometBFT, Carousel's leader rule on CometBFT and Docket. The [paired differences](precision/carousel/results/paired.csv) use a shared input stream within each group. The earlier Work/Flat control and the original 114 trials retain their own denominators. The default precision check includes both commands above.

## Reproduce Figures 1–4 and S1 and Tables VI and S13

From the repository root, use Python 3.11+ and pdfLaTeX. For the **five print figures** alone, run

~~~console
python -B precision/plots.py --out figures --pdf
~~~

Open `figures/Docket_Figures.pdf` for a one-page view. The same folder contains five individual vector PDFs, their LaTeX drivers and the editable TikZ in `fig/`.

To **recount the captures** and generate the figures, tables and paired report together, run

~~~console
python -B precision/reproduce.py --out check --pdf
~~~

Use a new directory for each command. Without TeX, omit `--pdf` to export the same checked sources. The full command also writes `check/index.html` for the tables and the paired plot. The [reproduction guide](precision/REPRODUCE.md) lists the inputs, dependencies and checks. No cloud access or third-party Python packages are needed.

## Integer bounds and service comparisons

Run `python -B precision/reproduce.py --out check` with Python 3.11+ in the repository root. Open [the verification guide](precision/REPRODUCE.md#integer-bounds-and-service-comparisons) for the exact block limit, the cost of silence, inclusion deadlines and the comparison with a fixed allocation. Open `check/index.html` for the common-height comparison, with the rank counts beside the full observation windows. The guide links the four service reports, fixed-order example and optional independent grid check.

## Precision 16, proposal omissions and loaded recovery

A [separate three-region follow-up](precision/high_rr/README.md) compares Work
and RR on the same integrated engine at 768 and 1,024 requests/s. Its observations
are separate from the original 113/114. Run `python -B precision/high_rr/check_rr.py`.

The [five-rate recount](precision/README.md#creator-rates-and-service-examples) checks the same validator's block rate in the regional pairs, the two local p99 contrasts and three seven-member scheduling examples. Run `python -B precision/creator_rates.py` from this directory. This is an offline analysis of existing captures.

A [local repeat](precision/repeat/README.md) preserves both sessions of the 24-network input-pressure test and the application callback measurements. Run `python -B precision/repeat/verify_local.py` from the repository root to recount both. This addition leaves the earlier protocol and regional records unchanged.

The [current study](precision/README.md) shares one prior-period work bonus among the validators. We check the damage a dishonest issuer can cause without changing anyone's vote. The code uses native-round progression and signed relay evidence. Experiments use four, seven or sixteen equal voters on four validator hosts and a separate generator.

Start with `python -B precision/verify_all.py` in a complete checkout. The [build and replay guide](precision/README.md) explains the additional steps for signature replay and finite model checking. No cloud account is required for verification.

* [Protocol changes](precision/period.patch), [model checks](precision/formal/), [service bounds](precision/math/readme.md) and [rounding residuals](precision/rounding.json)
* [Full network records](precision/data/), [matched costs](precision/tables/pairs.csv), [silent members](precision/tables/omission_pairs.csv) and [restart records](precision/tables/rejoins.csv)
* [Measurement definitions](precision/measurements.md), [trial order and analysis decisions](precision/analysis-plan.md) and [group summaries](precision/aggregates.json)

The [previous period study](period/README.md) used resolution one. The separate [regional release](regional/README.md) used cumulative caps and an additional timeout certificate. Their original study guides and recorded trials remain available. Do not pool these versions.

## Earlier three-region experiment

The [five-machine data, drivers and replay guide](regional/README.md) extend
the [single-host release](https://github.com/ermalimust/Docket-Verification/tree/v1.0.0).
From the repository root, run `python -B regional/verify.py` for the
regional recount. A second command in the guide enables native replay.
The original release remains available at tag `v1.0.0` with its original
checksums. The current root manifest covers both sets of files.

## Run the single-host and earlier checks

Extract the archive into a fresh directory, or clone the tagged source.
Run from the directory containing `SHA256SUMS`. A short local path helps
on Windows. Keep file contents and line endings intact.

```text
python -m pip install -r requirements.txt
python -B -X utf8 tools/verify_saved.py --node
```

The first command installs the Python dependency. The second needs no network
service. It reads the recorded inputs and verifies file checksums, signatures,
application transitions, trial membership and reported metrics. It recomputes
the 29 earlier tables and checks the final campaigns separately. Optional
Node.js checks replay signed prototype records and perform a fresh local
restart test at height 1,190. Omit `--node` to skip those checks.

Recorded environment: Windows 11 x64, Python 3.12.14, cryptography 50.0.2,
Node.js 24.13.1 and Go 1.26.5. The basic audit does not need Go.
To reconstruct native block identifiers, verify signed CometBFT commits,
repeat the creation-rule tests or launch fresh networks, follow
[the build and replay instructions](code/final/README.md).
The build needs Git and the pinned Go modules or a populated module cache.
It does not require an old project directory or a historical ZIP.

## Read the results

```text
python -B tools/key_results.py
```

This short reader needs only the Python standard library. It displays the
recovery groups, load and coverage tables, and changes in matched pairs
from the recorded counts. `ByEnd` excludes follow-up. `Total` includes it.
`Pending` counts successful replies before the deadline still unseen at that
deadline. The p99 covers only observed items. Use the verification command
above for the underlying signatures and traces.

To regenerate the three-panel figure, install NumPy and Matplotlib and run
`python -B tools/final_fig.py --output load.pdf`. This uses the eight-second
timing windows only.

## Single-host results

All 162 recovery networks used the same T validator build. They covered
2,076 common heights. The controlled matrix had 51 recovered locks with
matching signed prevotes. Twelve common outages, six rolling networks and
twelve lag tests are counted separately from the 132 matrix networks.
A shared outage was produced by stopping processes in sequence and leaving
them down together. The storage device was kept intact.

At 512 scheduled user claims/s and four validators, the following rates
are medians across eight networks per arm in the short study and four in
the longer repeat. Each rate uses distinct inputs read by the deadline.
The p99 column gives the median of per-network quantiles from dispatch
through first observation, including follow-up. It excludes unobserved
items. The final column gives counts summed over the eight short runs.

| Arm | Inclusions/s in 8 s | Inclusions/s in 24 s | p99 in 8 s study (ms) | Seen by 8 s / planned |
|---|---:|---:|---:|---:|
| P | 491.00 | 504.54 | 554 | 31,232 / 32,768 |
| A | 398.50 | 395.52 | 1908 | 26,580 / 32,768 |
| D | 408.06 | 402.50 | 1927 | 25,774 / 32,768 |
| T | 378.06 | 338.52 | 3143 | 23,910 / 32,768 |

In eight-second windows, the median paired change from P to T was
-22.3%. The change from D to T was -8.1%, with T lower in 5 of eight pairs.
These percentages summarize ratios within repetitions. At 2,048/s,
both D and T received many negative replies. The peak observed rate
in a short window does not establish sustained capacity.

In the independent seven-replica prototype study the median height
rates were 19.28/s in G and 8.50/s in L. These rates include empty
blocks and are not throughputs of accepted claims. The observed difference
does not isolate the cost of any individual write in T.

## Find a result

| Question | Records | What to check |
|---|---|---|
| Which version ran? | [Freeze](evidence/recovery3/freeze.json), [independent rebuild](evidence/recovery3/rebuilt.json) | Match the engine and application digests in each plan. |
| What happened after a crash? | [Recovery results](evidence/recovery3/combined.json) | All 162 planned networks on the frozen build. Earlier attempts remain separate. |
| Who created the block? | [Proposal checks](evidence/recovery3/origin.json), [Go test](code/final/origin_test.go) | Three saved conflicts, each with two positive and seven negative checks. |
| What did the observer see? | [Eight-second windows](evidence/final/main/runs.csv), [24-second windows](evidence/final/long/runs.csv), [paired changes](evidence/final/comparisons.json) | Count distinct user inputs seen by the deadline. Follow-up observations and requests never sent have separate columns. |
| Which long trials lacked records? | [First series](evidence/final/long-initial/tables.json), [diagnostic excerpts](evidence/final/long-initial/collector_excerpt.txt), [repeat](evidence/final/long/collection.ndjson) | The first series stopped after three reads failed once measurement had ended. The repeated series uses new keys. |
| How often did the application check work? | [Call counts](evidence/final/count/runs.csv) | Independent instrumented networks. No timing estimate from these runs. |
| How much did persisting unfinished votes cost in the signed prototype? | [G and L](evidence/final/local/runs.csv) | Compare changes in the minimum height over the observed span. The data include independent arrivals. |

**P** uses unmodified CometBFT with an opaque-payload control.
**A** keeps that engine and executes the claim application.
**D** adds a round-zero scheduler with native later rounds.
**T** uses certified round changes and durable records before signing.
Comparing P and T measures their combined difference. D and T also differ in
more than storage. **G** and **L** are separate signed prototypes.

The v1.0.0 trials in this section use one host. T requires equal native powers and a fixed
validator set of 4, 7, 10, 13 or 16 members. Recovery tests use 4 and 7.
Timing tests use 4. Here, the transport for certificates is local. Results do not
describe geographic performance, device power loss or unconditional progress.
Neither individual client requests nor peer copies are independent networks.

See the [earlier experiments](code/README.md) for the scheduler proofs'
arithmetic checks, prior storage comparisons, archived regional summaries
and additional run commands. Some older live re-executions require the
original release separately. The saved checks use the supplied evidence.
The full private archive, validator keys, unfiltered native logs and deployment
credentials are excluded. Public test data and the checksum list document
what was checked. They do not attest to the physical machine or its clock.

## Scope of the software

This is a research artifact. The pinned upstream CometBFT implementation
is fetched separately by the build driver. Its source and license remain
available in the [upstream v0.39.3 tree](https://github.com/cometbft/cometbft/tree/v0.39.3).
The patch files include contextual source lines. The original
[license](code/third_party/cometbft/LICENSE.txt) and
[notice](code/third_party/cometbft/NOTICE.txt) are included for those
upstream materials. Local changes are represented by the patch files
for initial proposer selection, certified rotation, recovery, and
the subsequent period-settlement revision.
Consult [the frozen build inputs](code/comet/source.json) and each patch for
the exact relationship to that version.

## Time to serve private queues

[Recount the separate three-region study](precision/private_queue/README.md) with `python -B precision/private_queue/check.py` from the repository root. Twelve matched triples compare Work, native CometBFT and round robin. The script uses one observer per network and keeps the three peers together within each comparison.

## Three-region high load and overload

[Recompute the matched Work, Stock and RR comparisons](precision/overload/README.md) from the repository root with `python -B precision/overload/report.py`. This reads the original client and block timestamps and reconstructs Table S16. Use `python -B precision/overload/check.py` for full signed input and application replay. The study uses separate hosts from the earlier measurements.
