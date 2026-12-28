# Reproduce the five Docket figures and Tables VI and S13

Use the release linked in the paper. Run these commands from the repository root with Python 3.11 or newer in ordinary mode. The programs read local files using the standard library. The optional PDF step uses pdfLaTeX with TikZ/PGF, standalone, geometry, amsmath, amssymb and xcolor. The paired report also needs booktabs. No fonts or files from the authors' machines are required.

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
