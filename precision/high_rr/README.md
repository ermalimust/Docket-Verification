# Same-engine controls at 768 and 1,024 requests/s

This directory holds a separate follow-up to the original three-region measurements.
Do not add its numerator or denominator to the primary campaign (113 captured out
of 114 planned networks). The original five-rate Stock comparison is in
[creator_rates.json](../creator_rates.json). There is no new Stock condition here.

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

Use a new directory for each command. Without TeX, omit `--pdf` to export the same checked sources. The full command also writes `check/index.html` for the tables and the paired plot. The [reproduction guide](../REPRODUCE.md) lists the inputs, dependencies and checks. No cloud access or third-party Python packages are needed.

## Recount without a cloud account

From the repository root, use Python 3.11 or later, without optimization.

```text
python -B precision/high_rr/check_rr.py
```

This checks the order and binary digests in the plans, signed input prefixes,
run records, request and block counts, empirical quantiles, paired differences,
order strata, link medians and the three output files. It compares the independent
recount with recorded verification summaries. Full vote and state replay requires
the [original build](../README.md) and the pinned Python dependency. Point
`--bins` to the rebuilt platform directory. For Windows use `windows-amd64`.

```text
python -B precision/high_rr/replay_rr.py --bins ../docket-precision-build/linux-amd64
```

The second command checks the original verifier and measurement code, replays
the two batches independently and compares the results with [results](results/).
The new driver sets the trial order only. No measured binary was recompiled for
this comparison. For general verification see [the release instructions](../README.md).
Neither command launches servers or signs new transactions.

## What the paired runs show

All 32 networks yielded a capture. The additional native replay covers 2,504
blocks and 9,605 commit signatures, including records outside the 32-second
window. Within the windows, 1,925 blocks decided in round zero. All 734 Work
blocks after the first settlement used unequal proposal weights.

| Offered/s | Policy | Reads by 32 s / planned | Two-second misses | Median run p99 (ms) | Beneficiary / all blocks | Beneficiary blocks/s |
|---:|:---|---:|---:|---:|---:|---:|
| 768 | RR | 192,748 / 196,608 | 0 | 966.3 | 145 / 573 | 0.566 |
| 768 | Work | 192,582 / 196,608 | 7 | 1,018.9 | 198 / 557 | 0.773 |
| 1,024 | RR | 253,905 / 262,144 | 175 | 1,541.9 | 104 / 406 | 0.406 |
| 1,024 | Work | 254,234 / 262,144 | 114 | 1,490.4 | 136 / 389 | 0.531 |

The beneficiary created more blocks under Work in all 16 pairs. Each condition
contributed 256 seconds at each rate. The pooled gains were 36.6% and 30.8%.
Every pair retained the direction of the gain when counting only the beneficiary's
blocks with user requests (194 vs 142 and 132 vs 98). All 296 missed deadlines
were unsent requests. All 917,208 acknowledged requests appeared by second 34.

The median of paired p99 differences was +49.8 ms at 768/s (7 increases)
and −51.0 ms at 1,024/s (4 increases). At 1,024/s it was +75.0 ms when
Work ran first and −217.2 ms when RR ran first, four pairs each. No single
latency ordering held across these windows. The two Beijing validator roles
exchanged Xeon Platinum 8475B and 8575C models relative to the original allocation.
Role assignments stayed fixed within each pair.

## Design

[protocol.json](protocol.json) is the locally timestamped plan prepared before the
measurements. It is not an externally registered protocol. [matched_rr.py](matched_rr.py)
uses the unchanged harness in [harness](../harness/). The two batches
`rrfirst` and `rrsecond` denote chronological halves. Either policy can go
first in either batch.

* Eight groups share one five-host allocation. Each group uses four new validators
  and one synthetic stream of signed two-unit claims with frequencies 3:1:1:1.
  The validator with the highest address receives the first three positions.
  Both policies run on the same integrated engine with the same claim checks.
  The Work configuration uses baseline 1, budget 3, resolution 16 and periods of
  20 blocks. RR rotates equally. Neither condition injects a fault.
* A group contains two adjacent pairs. Each offer has its own pair of fresh
  networks, one per policy. Both see the same validators, genesis and signed inputs.
  The lower rate uses a prefix of the higher-rate input stream. The three order
  choices (offer first and policy first at each offer) cover all eight combinations.
  Each choice is balanced in each batch. These are repeated observations on shared
  machines. Treat the matched group as the comparison unit.
* All attempts remain in [data](data/). A pair enters a contrast only if both
  attempts have a complete capture. The program never rematches observations.
  [hardware.json](hardware.json) describes the allocation without machine identifiers.
  [rtt.json](rtt.json) and [directions.json](directions.json) cover 12 directed
  validator links, with 32 warm TCP echo measurements per direction. These are
  link checks before injection, not application latency under load.

## Measurement and scope

* [runs.csv](runs.csv) gives one row per network. Each trial schedules 32 seconds
  of traffic, followed by up to 25 seconds of observation. The read rate counts
  distinct requests first seen by 32 seconds divided by 32. The two-second
  deadline starts at each scheduled send time. Its denominator includes every
  scheduled request, even if it was never dispatched. The dispatch-to-read p99
  uses observed requests including follow-up and the nearest rank rounded up.
  The scheduled p99 is separate. Report misses alongside the conditional p99.
* For block and creator rates the window is 0 through 32,000,000 microseconds
  at the ingress, including both endpoints. Count the header creator of every
  block in that window, including empty blocks, the initial equal period and
  partial periods. The beneficiary is the same address in both arms. Creation
  opportunities do not measure completion of private work.
* [paired.csv](paired.csv) gives Work minus RR within each matched pair, before
  display rounding. [summary.json](summary.json) gives counts, ratios of pooled
  totals, medians of per-run measurements, medians and ranges of paired differences,
  signs and summaries by which policy ran first. The median of differences need
  not equal the difference of medians. Equal window lengths let the pooled
  beneficiary gain use the ratio of created blocks. An offer is a target rate.
  A 32-second window does not establish stationary capacity.
* These controls compare policies on the integrated engine under this workload.
  They do not allocate a fraction of the earlier Work versus Stock gap to any
  single component. Different VM allocations and trial times can affect absolute
  rates. Absence of a consistent difference does not establish equivalence.

The public records contain synthetic claims, test public keys, signatures,
logical node labels, observations and build digests. They exclude private keys,
management sessions, cloud account and resource identifiers, addresses of cloud
hosts and administrative logs.
