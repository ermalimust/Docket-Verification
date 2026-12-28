# Reproduce Table VI, Figure S1 and Table S13

Use a checkout of the commit linked in the paper. From the repository root, run Python 3.11 or newer in ordinary mode. The command uses the standard library and reads local captures. It requires no network connection, cloud account, private key, paper source, Go build or TeX installation.

~~~console
python -B precision/reproduce.py --out docket-check
~~~

Open `docket-check/index.html`. Use a new directory outside `precision/` each time. To only check the numbers and print the rows, omit `--out docket-check`. For a two-page typeset report, use the following optional command with pdfLaTeX, geometry, booktabs and TikZ installed.

~~~console
python -B precision/reproduce.py --out docket-print --pdf
~~~

The program stops on an input mismatch, an inconsistent pairing or a difference from the paper's three source fragments. On success it reports

~~~text
Matched Table VI (10 rows), Fig. S1 (16 pairs) and Table S13 (16 rows).
~~~

## Outputs

| File | Contents |
|---|---|
| `index.html` | Standalone report with both tables and a vector preview. No scripts, downloads or external fonts. |
| `table_VI.csv`, `table_S13.csv` | Unrounded delays in **microseconds**. The median of two integer values can contain half a microsecond. |
| `table_VI.tex`, `table_S13.tex` | The paper's tabular environments. Printed delays are in **milliseconds**. |
| `figure_S1.tex`, `figure_S1.svg` | The TikZ drawing used in the supplement and an SVG preview from the same points. |
| `results.tex` | A two-page wrapper. The optional `--pdf` switch also creates `results.pdf`. |
| `sensitivity.json` | Run counts, matched differences and checks with other windows, block filters and request sets. |

## How to check a number

**Table VI.** Rows 1–8 use the original [four additional offers](data/curve/) and [512/s comparisons](data/compare/). The 512/s rows share four Work runs. Rows 9–10 use [a separate allocation](high_rr/) with eight Work–RR pairs at each offer. A group reuses identities and a signed input prefix at the two rates. Keep comparisons within the same allocation, rate and group. These 32 additional networks are separate from the original 113 captures in 114 planned trials.

Count the designated beneficiary's blocks at their first ingress read from 0 through 32,000,000 microseconds, including empty blocks. The beneficiary is the maximum validator address in a group. Its 3:1:1:1 workload and identity are checked in both arms. Work and Base are sums over runs. A win requires strictly more blocks in a pair. For the last two rows Work wins eight of eight at each rate, with block totals 198 versus 145 and 136 versus 104.

**Figure S1 and Table S13.** Both use the same 16 high-load pairs. For each run, take the nearest-rank 99th percentile of dispatch-to-first-read delays over observed requests, including follow-up. Compute Work minus RR before rounding. Table VI reports the median of these paired differences. Figure S1 shows each individual difference and which policy ran first. At 768/s the first pair has 1,008,730 minus 938,388 microseconds, or +70.3 ms as displayed. Subtracting the rounded whole milliseconds in Table S13 gives a different value.

Reads use the 32-second injection window. Miss counts scheduled requests outside the two-second deadline, including unsent requests. Blocks is the beneficiary count over all observed blocks in the window. All pairs remain in the main comparison. The common-dispatch, fully dispatched, nonempty-block and fixed-height analyses are post hoc checks on the same runs.

## Verification path

1. [The entry point](reproduce.py) runs the [original high-load counter](high_rr/check_rr.py) on both batches. It checks the regenerated run and pair CSVs and summary against the recorded files.
2. [An independent pass](high_rr/sensitivity.py) checks the plans, input and capture digests, proposer fields, request timestamps, run order and pairing. The entry point compares the second pass with all displayed run columns and [plot coordinates](high_rr/plot_pairs.py).
3. The two generated table fragments and the TikZ source must match fixed SHA-256 digests taken from the paper, with LF endings and a final newline. They are generated from the records before this comparison. The [browser preview](high_rr/paper_preview.py) uses the same rows and points. The wrapper and PDF metadata are outside this check.

For the original [signature, state and model checks](README.md), follow the separate build instructions there. The offline reproduction does not rerun timing trials or authenticate new votes.

### Individual commands

~~~console
python -B precision/high_rr/sensitivity.py --out fresh-counts.json
python -B precision/high_rr/plot_pairs.py --out fresh-figure.tex
~~~

The plotting-only command checks the released run and pair CSVs. Use the main command for the complete path from captured records. The unfiltered `precision/verify_all.py` run includes the read-only reproduction.
