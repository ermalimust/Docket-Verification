# Docket with resolution 16 and matched fault experiments

## Worker blocks and local checks (VII-I, S13 and S14)

Run from the repository root. Use Python 3.11 or later. The first command
uses the standard library. The second requires the cryptography package.

~~~console
python -B precision/sigcache/creators.py
python -B precision/local4/replay.py
python -B precision/local4/tails.py precision/crash
~~~

The [worker counts](sigcache/README.md) use the 36 matched regional
records. The [four local trials](local4/README.md) provide the sparse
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
and recomputes the two deadline measures. The [experiment guide](sigcache/README.md)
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
[comparison guide](crash/README.md) defines both clocks and links the JSON output.

## Two validators stop completely (Table V and Supplement Table S17)

Run `python -B precision/crash/report.py` from the repository root. This command checks
the six independent groups of three matched networks, including the process exit records
and five surviving commit signers. It recounts service times and compares both tables
with the saved rows. See [the replay instructions](crash/README.md) to verify
signed claims, votes, proposer choices and blocks or to export the paired differences.
The separate [proposal omission study](carousel/README.md) keeps all seven validators voting.

## Two silent proposers among seven validators (Table V and Table S14)

Use Python 3.11+ at the repository root. These commands recount all 18 networks, check the saved outputs and display the rows for both tables.

~~~console
python -B precision/carousel/report.py
python -B precision/carousel/rows.py
~~~

The [replay guide](carousel/README.md) describes how to rebuild the binaries and check signatures and proposer decisions. The [six matched groups](carousel/results/trials.csv) compare stock CometBFT, Carousel's leader rule on CometBFT and Docket. The [paired differences](carousel/results/paired.csv) use a shared input stream within each group. The earlier Work/Flat control and the original 114 trials retain their own denominators. The default precision check includes both commands above.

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

Use a new directory for each command. Without TeX, omit `--pdf` to export the same checked sources. The full command also writes `check/index.html` for the tables and the paired plot. The [reproduction guide](REPRODUCE.md) lists the inputs, dependencies and checks. No cloud access or third-party Python packages are needed.

## Integer limits and service comparisons

The [verification guide](REPRODUCE.md#integer-bounds-and-service-comparisons) explains the exact bound for committed blocks. Open `check/index.html` for the common-height comparison, with the rank counts beside the full observation windows. The guide links the four service reports, fixed-order example and optional independent grid check.

## Creator rates and service examples

Run from the repository root with Python 3.11 or later. No network, keys, cloud instances or new timing trials are required.

```text
python -B precision/creator_rates.py
python -B precision/creator_rates.py --json
```

The [script](creator_rates.py) recomputes the [report](creator_rates.json) before printing it. The standard unfiltered `precision/verify_all.py` check calls it too. Release files, raw measurements and model checks have separate roles. Run the native verification below to replay signatures and application state.

**Observed blocks per second.** For each matched group, the highest address receives three of the six positions in the signed input pattern. We track that address even in Stock, which treats the inputs as opaque. We use each block header's proposer at the first ingress read in the closed interval from 0 to 32,000,000 microseconds. All selected blocks decided in round zero. The count includes blocks without user records, initial equal weights and partial periods. The denominator is the sum of observation times per condition. This is a comparison of opportunities in fixed windows. A turn need not serve a pending task.

For each trial and pooled condition, `share_percent` is 100 times the beneficiary's block count divided by all blocks read, `total_per_second` is all blocks divided by elapsed seconds, and `per_second` is the beneficiary's count divided by the same seconds. Pool by summing counts and window durations first. Before rounding, the beneficiary's rate equals its share as a fraction times the total block rate.

| Offered/s | Seconds per arm | Work count | Stock count | Work share | Stock share | Work total/s | Stock total/s | Work creator/s | Stock creator/s |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 128 | 64 | 59/170 | 49/193 | 34.71% | 25.39% | 2.66 | 3.02 | 0.922 | 0.766 |
| 256 | 64 | 63/178 | 48/193 | 35.39% | 24.87% | 2.78 | 3.02 | 0.984 | 0.750 |
| 512 | 128 | 114/322 | 99/393 | 35.40% | 25.19% | 2.52 | 3.07 | 0.891 | 0.773 |
| 768 | 64 | 50/141 | 50/197 | 35.46% | 25.38% | 2.20 | 3.08 | 0.781 | 0.781 |
| 1,024 | 64 | 35/101 | 49/194 | 34.65% | 25.26% | 1.58 | 3.03 | 0.547 | 0.766 |

Work and RR ran on the same modified engine at 512/s. The beneficiary created 114 versus 79 blocks (+44.30%), with differences of 9, 7, 8 and 11 in group order. The original 768/s and 1,024/s pairs compare Work with Stock. A [separate follow-up](high_rr/README.md) pairs Work with RR at these two offers on a new five-host allocation. The original samples, five-rate analysis and 113/114 count are unchanged. Run `python -B precision/high_rr/check_rr.py` for just the follow-up. The standard check includes it, and an unfiltered check with `--build` adds native replay of both batches.

At 512/s there were three gains and one tie, for a pooled gain of 15.15%. The same address produced 89 of 240 Work blocks in the twelve complete periods after settlement. That subset has a different denominator. At 768/s both pairs tied at 25 blocks each. Counting only blocks with user records gives 49 versus 50 at 768/s and 33 versus 47 at 1,024/s. The tested rates cannot locate an exact crossover load.

**Local p99 comparison.** The script reuses the [local counter](repeat/verify_local.py) on the repeat captures to reconstruct both triplets at 1,024/s. It computes (Work − Validate) / (Work − Stock) from integer microseconds, giving 746972/1100561 and 474040/759906, or 67.87% and 62.38%. The comparison includes differences in batching and does not isolate individual engine costs.

**Service examples.** With baseline 1 and resolution 16 the [period selector](math/period_check.py) awards the entire bonus to rank 1. Starting from zero, each word gives the one-based ranks charged for one block. Only its final rank creates the block. For budget 3 with ranks 3 and 4 silent, priorities return to zero after eight blocks and ranks 1 and 2 together create 13 of 20. When ranks 1 and 2 are silent instead, the [second implementation](math/silent_patterns.py) checks 19 failed turns at budget 3 and 15 at budget 2. The latter is an offline example. The original Work/Flat control used equal weights under Flat.

The [second local session](repeat/README.md) reports both 24-network pressure sequences and both sets of 63 callback observations. It also includes checks of the sequential block-sync configuration, tie order, regional control comparisons and rounding. Run `python -B precision/repeat/verify_local.py` separately after the main verification. Regional records and the source patch are unchanged.

The [implementation](period.patch) uses a common bonus of 3 baseline units, 16 integer ticks per unit and a 20-block period by default. A new period starts with zero priorities. Job keys remain spent. A false claim can affect the next period directly and can have longer effects through omissions or duplicate exclusion. This implementation uses equal votes and a fixed committee. The experiment certificates and synthetic inputs are for isolated tests.

The [earlier period version](../period/README.md) uses resolution 1. The [historical regional version](../regional/README.md) uses cumulative balances and a separate timeout certificate. Old timing observations are never counted as trials of the new implementation.

**Study map.** The main campaign has 114 scheduled trials, including 3 calibration trials. The [omission comparison](tables/omission_pairs.csv) is a separate seven-voter experiment. The first two addresses suppress proposals at heights 21 through 40 while remaining able to vote. Inspect the [individual exposure windows](tables/omissions.csv) and [per-height paths](tables/paths.csv) together. The [echo records](rtt.json) were collected before workload injection. The [fixed-input calculation](rounding.json) applies both resolutions to observed credit vectors from each version without replaying an alternative network. The [interrupted local sequence](results/queue-interruption.json) is excluded in full from the 28 private-queue trials.

**Incomplete observation.** The original 16-member joint stop ended while the controller was reading a WAL path, before any restart request. The [partial check](partial_check.py) verifies that five processes had been targeted for shutdown and that the eleven others had not been asked to stop. With a rebuilt Go tree it verifies all 32 signed target votes against the original genesis. This trace does not demonstrate recovery or support a throughput estimate. See the [redacted error](capture-error.json), [post-plan diagnostic](diagnostic.md) and [log observation change](observer.py). The [block-level readout](readgaps.json) locates requests at or above each run's empirical p99. These checks were added after seeing the incomplete trace or the latency observations.

**Start with the results.** [Grouped estimates](aggregates.json) contain group sizes, counts, matched effects, replay denominators and the finite-window criteria. Use [the table guide](measurements.md) to read the fields.

[Trial counts](tables/totals.csv), [trial-level observations](tables/attempts.csv), [matched pairs](tables/pairs.csv), [target votes](tables/turns.csv), [restarted members](tables/rejoins.csv), [request cohorts](tables/phases.csv), [within-run windows](tables/windows.csv), [settlement periods](tables/periods.csv), [follow-up cutoffs](tables/followup.csv), [private queues](tables/queues.csv), [earlier timing pairs](tables/previous.csv) and [two earlier local batches](earlier/tails.csv) are plain CSV files. Each row in the observation tables identifies its original trial by suite and index. Omitted controls or incomplete captures never count as successful trials. See [the capture guide](measurements.md) for the denominators.

For the link calibration use `python -B precision/verify_rtt.py`. It checks both the frozen local file and the transmitted Python text. Loading the file in text mode converted a final CRLF on an empty line to LF before dispatch. The original `echo_rtt.py` self-check expects that transmitted byte sequence. The wrapper reproduces it in a temporary directory.

The [frozen execution manifest](release.json) identifies the original drivers and the binaries for all measurements. The additional WAL observer derives a separate pair of driver hashes. Its records stay separate. The [analysis decisions](analysis-plan.md) preceded the first regional trial. The [extra rates](curve-design.md), local stress order and omission design were specified before this campaign. The [patch](period.patch) is against the pinned predecessor source obtained by the rebuild command below. No production credentials, executable validator binaries or private network inventories are required to check the records.

## Reproducing the main observations

Treat the network as the repetition. Each entry uses a new network. The three-region machines, the failure injections and the local queue application answer different questions.

| Measurement | Records | Observation |
| --- | --- | --- |
| 512/s, four paired 32-second injections | [Read counts and delays](tables/attempts.csv), [matching](tables/pairs.csv) | Work read 0.19% to 1.24% fewer than Stock by the cutoff. Dispatch-to-read p99 increased by 124 to 205 ms. All scheduled items were read by 33 seconds. |
| 1,024/s, two more 32-second pairs | [Pairing](tables/pairs.csv), [cutoff sensitivity](tables/followup.csv) | Work read 2.41% and 0.74% fewer during injection. The paired p99 values rose from 650 to 1,637 ms and from 648 to 1,321 ms. Ten requests were never sent in the second Work run. |
| Work over 96 seconds | [Binned observations](tables/windows.csv), [run totals](tables/attempts.csv) | All 13 default-budget trials passed the finite test. At 1,024/s the two slopes of outstanding requests were positive at 0.46 and 2.89 requests per second. Eight of 196,608 scheduled items were unsent. No steady-state capacity follows. |
| Activation at 512/s | [Settlements](tables/periods.csv), [rounding](rounding.json) | 267 of 322 Work blocks used unequal weights. Holding admitted claims fixed, 64 of 64 member-periods receive bonuses at resolution 16, versus 16 at resolution 1. |
| Two non-proposing voters out of seven, 128/s | [Per-height traces](tables/paths.csv), [window sensitivity](tables/omissions.csv) | Each of two Work networks had 19 failed turns in 20 heights versus eight under Flat. Block rate fell from 0.429–0.432 to 0.211–0.212 per second. Both policies had four heights with two failures in each run. |
| Primary stop trials | [Re-entry](tables/rejoins.csv), [vote history](tables/turns.csv) | 25 of 26 captures complete. Of 61 restarted voters, 57 repeated their signed precommit and four caught up. All later signed a commit. 1,728 of 403,156 acknowledged requests were unseen by follow-up. |
| Separate 16-member joint restart, 512/s | [Observation plan](diagnostic.md), [restart records](tables/rejoins.csv) | All eleven first starters repeated the signed vote and five later starters caught up. The quorum took 2.12 seconds and all sixteen took 5.88 seconds. Of 22,731 acknowledgments, 342 were still unseen. |
| Private queues in local four-member runs | [Actual tasks](tables/queues.csv) | With the mixed work seed, the beneficiary served seven of eight pending tasks under Work versus five under RR. Other members gave up two slots. |

A failed observation never contributes an inferred client count or replay. The 512/s effects are computed within matched groups. The p99 includes observed requests. Deadline proportions include every scheduled request, including unsent and unseen requests. See [measurement definitions](measurements.md) before comparing different windows.

The 114 primary trials produced 113 complete observations, with 13,732 blocks and 59,586 commit signatures in those prefixes. [Recounted totals](aggregates.json) distinguish 10,976 primary in-window blocks from the full prefixes. The four sustained omission trials and the one follow-up bring the complete regional record count to 118 of 119. These are three separate groups.

### Outcome of the post-plan log check

We used the original binaries and a new input set in the single additional regional trial. All 16 stopped processes had both an active log and a numbered segment. The local observer trial also found both kinds of file for every stopped voter. Neither reproduced the missing head. The forced-rotation check makes one possible explanation testable. It cannot establish why the original observation was interrupted.

The regional target at height 21 carried 349 requests. The eleven first starters repeated the original vote. Of the remaining five, two reopened at committed height 25 and three at 26. All sixteen later signed commits. The 48-second trial scheduled 24,576 requests. Of these, 22,389 were read by follow-up and 22,040 met the two-second deadline. The 2,187 without a read had 1,332 missing transport replies, 513 RPC errors and 342 positive replies. Conditional p99 was 4.89 s. We exclude these figures from the statistics for the 25 original complete stop trials. See the [verification output](results/logcheck.json) and [recount](tables/attempts.csv).

## Recount without a cloud account

Use Python 3.11 or later from the root of a complete checkout. Keep file bytes and line endings unchanged. Use ordinary mode without `-O`. The standard library is enough for the first command.

~~~text
python -B precision/verify_all.py
~~~

This checks the file manifest, independently recounts the finite service cases, checks the stored model outputs, recomputes callback summaries and rebuilds the published CSVs from the stored records. Some of the CSVs also use the checked summaries in `results/`. This command skips native signature verification, recompilation and TLC. To save another set of CSVs in a new empty location run `python -B precision/recount.py --output ../new-tables` with a path that does not yet exist.

## Rebuild and verify the signed records

Use x86-64 Linux or Windows, Git, the Go 1.26.5 toolchain on PATH, and the pinned Python dependency in the root `requirements.txt`. We used Python 3.12.14 and cryptography 50.0.2 for analysis. The build uses the Go module cache and may need access to public Go dependencies the first time. The implementation is reconstructed from the archived release and the patch. Use a short new directory outside the repository and outside any sync folder. Logical paths such as `../docket-precision-build` below can be replaced with absolute paths.

~~~text
python -m pip install -r requirements.txt
python -B precision/rebuild.py ../docket-precision-build
python -B precision/verify_all.py --build ../docket-precision-build
~~~

The build compares the Linux and Windows hashes before accepting the output. The executable directory used on the five hosts is `bin/` under the new build. The independently compiled `blocks` and `audit` programs run locally during verification. The script checks the signed task fixtures and reconstructs ordered admissions, block bytes, part sets, native commits, proposed post-state markers, proposer choices and cut records. It then repeats the local queue, key-switch and storage checks. The [height 1190 test](durability.py) runs a temporary Go test overlay on the rebuilt application. Over 1,210 synthetic commits it checks the reopening of both indexes six times, one tentative successor replayed to the same bytes and four refusals to open inconsistent histories. It also checks the settlement at height 1200. This test does not start a validator network. Allow working space for the checkout, module and build caches and transient decompressed blocks. An individual campaign can be checked with `--build ../docket-precision-build --campaigns-only --only pilot`. See [local checks](math/readme.md) for a separate comparison using Go function bodies.

## Rerun the bounded models

Use Java 17 and the [official TLA+ tools 1.8.0](https://github.com/tlaplus/tlaplus/releases/tag/v1.8.0). The driver checks the supplied JAR hash. It does not download software. Replace `JAR` with the absolute path to that file.

~~~text
python -B precision/verify_all.py --models-only --build ../docket-precision-build --jar JAR
~~~

[Model boundaries](formal/public/README.md), [ready-set gap](formal/gap/README.md), [propagation check](formal/availability/verify_propagation.py) and [native envelope checks](formal/envelope/README.md) describe the abstraction and the deliberately changed controls. A negative control in TLC is a counterexample to a modified rule or property. It is not an observed deployment failure. The Go projection comparison supplies a predecessor and checks a finite graph. It does not verify every instruction, network interleaving or crash point of the integrated engine.

See [deployment and new measurements](deployment.md) only to run new experiments. There is no need to rent machines to reproduce the archived results.


## Interpretation and plots

The four-validator study `compare` uses a 32-second injection window
without detailed per-vote tracing. `loaded` uses the same offered rate
with message gates and vote tracing. Its six unique conditions include
two matched hold controls without exits and an unperturbed baseline. The additional seven- and sixteen-validator
process groups share four physical validator hosts. Only the separate
96-second trials enter the finite stability test. Consult the
[deployment notes](deployment.md) for timing and placement and
the [additional local pressure plan](pressure-plan.md) for the longer
range of local offered rates.

For the paper's five figures, use [the TikZ workflow](REPRODUCE.md) above.
The earlier `precision/figures.py` command remains available for alternative
statistical plots in SVG, PDF and PNG. That separate tool uses Matplotlib and NumPy.

## Time to serve private queues

[Recount the separate three-region study](private_queue/README.md) with `python -B precision/private_queue/check.py` from the repository root. Twelve matched triples compare Work, native CometBFT and round robin. The script uses one observer per network and keeps the three peers together within each comparison.

## Three-region high load and overload

[Recompute the matched Work, Stock and RR comparisons](overload/README.md) from the repository root with `python -B precision/overload/report.py`. This reads the original client and block timestamps and reconstructs Table S16. Use `python -B precision/overload/check.py` for full signed input and application replay. The study uses separate hosts from the earlier measurements.
