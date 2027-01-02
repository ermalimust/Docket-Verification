# Reproduce the five Docket figures and Tables VI and S13

Download the full repository at the cited commit. Keep `precision/` and `regional/` together. Run these commands from the repository root with Python 3.11 or newer in ordinary mode. The programs read local files using the standard library. The optional PDF step uses pdfLaTeX with TikZ/PGF, standalone, geometry, amsmath, amssymb and xcolor. The paired report also needs booktabs. No fonts or files from the authors' machines are required.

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

## Figures only

~~~console
python -B precision/plots.py --out figures --pdf
~~~

Open `figures/Docket_Figures.pdf` for a single page at publication size, or use `Fig1.pdf` through `Fig4.pdf` and `FigS1.pdf` individually. The individual pages have a 4 pt margin. To edit the figures, use the fragments in `figures/fig/` and compile the corresponding driver from `figures/`, for example `pdflatex Fig2.tex`. Regenerating into a new directory preserves the original input checks.

| Figure | Input | What the program checks |
|---|---|---|
| 1 | [Settlement diagram](tikz/example.tex) | For eight units of work, the proposal weights change from (16,16,16,16) to (64,16,16,16) at settlement. Voting powers stay equal. This is an example. |
| 2 | [Attempts](tables/attempts.csv) | 12 matched Stock–Work pairs across five offers. The decrease uses ingress reads within the same window. Delays are in seconds. |
| 3 | [Windows](tables/windows.csv) | Eight 12 s bins at each offer in each panel. Points show medians, whiskers show ranges. Pending counts are divided by the offered rate. |
| 4 | [Attempts](tables/attempts.csv) | Six conditions with six runs each. Dots show the runs, diamonds show the within-condition medians. |
| S1 | [Runs](high_rr/runs.csv) and [pairs](high_rr/paired.csv) | 16 additional Work–RR pairs. Check run order, beneficiary block differences and signed p99 changes against both tables. |

[The plot builders](plot_data.py) emit the three statistical drawings for the main text. They use [a common style](tikz/graphstyle.tex). [The paired plot](high_rr/plot_pairs.py) retains its original coordinates and [the print wrapper](tikz/rr-style.tex) sets its typography and rule spacing. [The figures command](plots.py) verifies the input tables, then compares all seven figure fragments and the overview source with fixed SHA-256 digests. This check covers source bytes, including line endings. PDF bytes can vary with the TeX installation.

## Figures and tables from the recorded observations

~~~console
python -B precision/reproduce.py --out check --pdf
~~~

This includes the same figures. It first recomputes the two main-text CSVs using [the observation counter](recount.py) and compares them byte for byte with the released tables. It also reconstructs Figure S1 from the additional captures and checks it against the drawing from the two released CSVs. The original and additional regional allocations remain separate.

Use a new output directory outside `precision/` each time. Omit `--pdf` from either command to export checked TeX without installing TeX. Omit both options for read-only validation. The full command prints the table rows unless given `--quiet`. The fast path needs only `precision/plots.py`, `precision/plot_data.py`, `precision/tikz/`, the four CSVs above and `precision/high_rr/plot_pairs.py`. Keep their relative paths. For the full recount use the complete checkout.

## Outputs

| File | Contents |
|---|---|
| `fig/*.tex` | All seven inputs as used in the article and supplement. |
| `Fig1.tex` through `Fig4.tex`, `FigS1.tex`, `Docket_Figures.tex` | Standalone drivers and a one-page overview. The `--pdf` switch adds six vector PDFs. |
| `index.html` | Full command only. Offline table report and a vector preview of S1, with links to the typeset reports when available. |
| `table_VI.csv`, `table_S13.csv` | Unrounded delays in **microseconds**. The median of two integer values can contain half a microsecond. |
| `table_VI.tex`, `table_S13.tex` | The paper's tabular environments. Printed delays are in **milliseconds**. |
| `figure_S1.tex`, `figure_S1.svg` | The inner TikZ drawing and an SVG preview from the same points. Use the standalone FigS1 driver for the typeset version. |
| `results.tex` | A two-page report with the two tables and the print version of Figure S1. The optional `--pdf` switch also creates `results.pdf`. |
| `sensitivity.json` | Run counts, matched differences and checks with other windows, block filters and request sets. |

## Integer bounds and service comparisons

For the individual limits and budget rule in Theorem 6 and Sections S1.2
and S7.2, run `python -B precision/math/theorem6.py` from the repository
root. This separate command prints its results to the terminal. Use
`--json` for all four worked paths and the grid counts. The
[guide](math/readme.md#theorem-6) describes how to compare them with
[the expected report](math/theorem6.json).

The main command writes four JSON reports on service with `--out`. To print the same reports separately, run from the repository root

~~~console
python -B precision/service_bounds.py
python -B precision/service_checks.py
python -B precision/allocation_checks.py
python -B precision/exclusion_gap.py
~~~

### Bounds

[The integer checker](service_bounds.py) starts a period with zero priorities. The final member of each list creates the block. The other entries count failed charges. A relay adds nothing to this path.

For disjoint groups of sizes `k` and `ell`, write `d` for an upper limit on the **second group's turns**. Put `v = 1 + d // ell`. The first group has at most

~~~text
R(d) = k*v + c*(d + (n - ell)*v) // (n*b)
~~~

For `B` commits and an allowance of `d` **failures** by the second group, `maximum` finds the largest integer `z` from 0 through `B` satisfying `z <= R(B-z+d)`. This maximum ranges over tie positions, allowed allocations and failure paths. Its witness ranks the first group first and the second last. One member of the first group must be able to receive the whole bonus. All first-group turns succeed, the first `d` turns of the second group fail, and those outside both groups always fail. Attainment describes a scheduling path. For a fixed tie rank or a restricted award the upper bound can have slack. When every outsider succeeds, dropping the last successful turn gives at most `min(k*B, R(B-1))` failures by the first group with `ell=n-k`. With seven members and two silent, the first 20 blocks attain eight failures under equal weights, 15 at budget two and 19 at budget three. The budget-two case is an offline replay.

* `exhaustive` uses turn counts to select among eligible members. It merges identical count and block vectors at each height. It enumerates all four-member integer bonus profiles at baseline one and budgets one through three, rounds 0–4, one to four commits, every disjoint nonempty group pair and failure allowances 0–4. All 360 grid maxima agree with the formula.
* `constructions` independently increments priorities and debits winners. It checks 583,200 prefix maxima and 4,860 first-inclusion thresholds over the parameter grid in `witness_grid`. The latter takes the first group to be the complement of the second. Every successful creator in the second group includes a continuously eligible request seen before the reset.
* [The longer prefix check](math/period_check.py) is also part of `verify_all.py`. It checks the relative limit for every ordered pair of disjoint nonempty groups over 2,052,972 charged prefixes, including positions within a height.

### Observations and count-only replays

[The service counter](service_checks.py) reads the released input lists and timestamped observations. The four cases under `analytical` change the identity of the worker receiving three of six two-unit jobs. For each comparison rule fix its initial state and random choices independently of the beneficiary. Assume round-zero successes and a full signer list for each available prior commit in both periods. A rule using only proposer and signer identities sees identical prefixes in the four cases. Docket gives each designated worker seven blocks in its case.

* `comparisons.initial_512` separates blocks made by the beneficiary from shared requests naming that member. The latter count uses the first 32 seconds at ingress. `encoded_bytes` partitions each serialized input in 14 fixture lists, including the signature field.
* `comparisons.high` reports the additional eight pairs at each high load. Times are microseconds. Batch medians and the range of leave-one-pair-out medians use per-network p99 differences. Heights 21–40 use reconstructed credits for Work. Fixing weights at `[24,24,24,40]` for the known beneficiary gives 56 of 160 blocks at each rate. The measured counts are 59 under Work and 40 under RR. Permuting the four tie positions and replaying fixed weights yield counts only. These calculations add no timed trials.
* `primary_stops` counts 25 complete primary stop trials. It separates reads through follow-up from scheduled requests meeting two seconds, and counts positive acknowledgments still unread at the cutoff. The separate diagnostic and the incomplete joint attempt are outside these totals.

### Common heights, observation windows and relabeling

[The allocation counter](allocation_checks.py) reads the original 28 comparison and 16 rate-curve captures and the separate 32 high-load captures. It verifies the compressed records against their digests and checks each observed creator against the round-zero block header.

* `address_ranks.csv` and `allocation_checks.json` reproduce the allocation comparison in S7.2. Ranks follow ascending addresses within a run. At 512/s the four groups contribute heights 21 through 80 to each policy. History uses the commit for height `h-1` recorded in block `h` to choose the creator at `h+1`. The counter checks all 240 choices. Its constructed full-list cycle is separate from the recorded lists. Recent has all four weights at 64 and agrees with RR throughout these heights.
* The `created` and `blocks` columns in `at_512` use first ingress reads in the full 32 seconds, including empty blocks. Each pair shares one input list. The four 512/s Work runs recur across policy comparisons. `subject_read` counts requests naming the worker, regardless of which member created the block.
* `block_bytes.csv` gives the numerators and denominators for both 1,024/s Stock pairs. Sum serialized block bytes at ingress in the 32 seconds, divide by distinct user requests read in those blocks, then subtract the Stock ratio from the Work ratio. The inputs in both arms include the same signature fields.
* `heights_21_40` uses the initial four Work runs at 512/s and the eight additional Work runs per higher offer. For each, reconstruct the weights from heights 1 through 20, match the event and replay heights 21 through 40. Relabel the four work roles in all 24 ways, including repeated weight vectors when peers tie. These 480 checks hold the settlement output fixed up to permutation. They predict counts only. `constructed_counts` also enumerates all 1,771 four-member count vectors summing to 20 and gives two fixed assignments for a known worker. The 56 and 64 counts each repeat a fixed schedule eight times.

### Examples and independent enumeration

[The exclusion example](exclusion_gap.py) checks the growing count discrepancy at two resolutions for 4,096 heights per scale. It also enumerates every integer bonus vector up to the cap for a four-member, two-block example with three responsive peers. The target's best count is two in the first tie position and one in each later position.

The following larger grid check runs separately with Node.js 18+ and no packages. Redirect standard output to a file if desired.

```sh
node precision/math/exact_grid.cjs
```

[This independent checker](math/exact_grid.cjs) selects from the turn-count expression and branches on the creation round. It traverses every path, reusing count comparisons at equal states only after traversal to that prefix. For a group of size `k` it suffices to check the `ell` outsiders with the fewest failures. For the relative count inequality it checks the largest `k` and smallest `ell` counts.

| Members | Baseline and budget in ticks | Blocks | Charges per block | Peer failures allowed | Prefixes | Maxima |
|---|---|---|---|---|---|---|
| 4 | 16 and 48 | 1–3 | 1–8 | 0–12 | 158,103,400 | 234 |
| 7 | 1 and 3 | 1–4 | 1–14 | 0–8 | 4,964,400 | 756 |
| 4 | 3 and 8 | 1–5 | 1–6 | 0–6 | 4,618,350 | 210 |

For an independent inversion let `r = B+d-z`, `a = n*b`, `A = k*a+(n-ell)*c`. Multiplying the integer constraint by `a` gives `(a+c)*r + A*floor(r/ell) >= a*(B+d)-A`. Each complete group of `ell` steps contributes `ell*(a+c)+A`. Take the minimum sufficient number of groups and residual steps, with `r >= d`, then recover `z`. The checker also rules out `z+1` whenever `z < B`. It compares 1,200 exact grid maxima and checks 5,184,000 prefixes of the constructive rule for committees of 4, 7, 10, 13 and 16 members. These are finite arithmetic checks. The general proof is in Theorem 6.

## How to check a number

**Table VI.** Rows 1–8 use the original [four additional offers](data/curve/) and [512/s comparisons](data/compare/). The 512/s rows share four Work runs. Rows 9–10 use [a separate allocation](high_rr/) with eight Work–RR pairs at each offer. A group reuses identities and a signed input prefix at the two rates. Keep comparisons within the same allocation, rate and group. These 32 additional networks are separate from the original 113 captures in 114 planned trials.

Count the designated beneficiary's blocks at their first ingress read from 0 through 32,000,000 microseconds, including empty blocks. The beneficiary is the maximum validator address in a group. Its 3:1:1:1 workload and identity are checked in both arms. Work and Base are sums over runs. A win requires strictly more blocks in a pair. For the last two rows Work wins eight of eight at each rate, with block totals 198 versus 145 and 136 versus 104.

**Figure S1 and Table S13.** Both use the same 16 high-load pairs. For each run, take the nearest-rank 99th percentile of dispatch-to-first-read delays over observed requests, including follow-up. Compute Work minus RR before rounding. Table VI reports the median of these paired differences. Figure S1 shows each individual difference and which policy ran first. At 768/s the first pair has 1,008,730 minus 938,388 microseconds, or +70.3 ms as displayed. Subtracting the rounded whole milliseconds in Table S13 gives a different value.

Reads use the 32-second injection window. Miss counts scheduled requests outside the two-second deadline, including unsent requests. Blocks is the beneficiary count over all observed blocks in the window. All pairs remain in the main comparison. The common-dispatch, fully dispatched, nonempty-block and fixed-height analyses are post hoc checks on the same runs.

## Paired report checks

1. [The entry point](reproduce.py) runs the [original high-load counter](high_rr/check_rr.py) on both batches. It checks the regenerated run and pair CSVs and summary against the recorded files.
2. [An independent pass](high_rr/sensitivity.py) checks the plans, input and capture digests, proposer fields, request timestamps, run order and pairing. The entry point compares the second pass with all displayed run columns and [plot coordinates](high_rr/plot_pairs.py).
3. The two generated table fragments and the TikZ source must match fixed SHA-256 digests taken from the paper, with LF endings and a final newline. They are generated from the records before this comparison. The [browser preview](high_rr/paper_preview.py) uses the same rows and points. The wrapper and PDF metadata are outside this check.

For the original [signature, state and model checks](README.md), follow the separate build instructions there. The offline reproduction does not rerun timing trials or authenticate new votes.

### Individual commands

~~~console
python -B precision/high_rr/sensitivity.py --out fresh-counts.json
python -B precision/high_rr/plot_pairs.py --out fresh-figure.tex
~~~

The last command checks just the released run and pair CSVs and emits the inner drawing of S1. Use the main command for the complete path from captured records. The unfiltered `precision/verify_all.py` run includes the read-only reproduction.
