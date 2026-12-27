# Docket on five machines in three regions

This directory contains a complete offline replay of the regional campaign.
The base software comes from [v1.0.0](https://github.com/ermalimust/Docket-Verification/tree/v1.0.0).
[PIN.json](kit/PIN.json) records that earlier commit and its **original**
manifest digest. Its 65 selected files are included here, byte for byte.
The five-role controller, relay and network receipts are new. No cloud
account is needed to check the saved results.

## Reproduce the comparisons

Run these commands from the **root of this repository** without converting
line endings. Use a short local checkout on Windows.

```text
python -B -X utf8 regional/verify.py
```

This uses Python 3.11+ and the standard library. It checks SHA-256 digests,
the five schedules, source identities, path summaries and request counts,
then regenerates the independent CSV files in a temporary directory.
[paper_tables.py](paper_tables.py) reads individual responses and block
observations, recomputes the paired changes and early and late quantiles,
matches successful proof replies to inbound receipts, and compares the
numbers with [paper.json](analysis/paper.json). For a short readout run
`python -B regional/paper_tables.py`. This count alone does not validate
signatures. Use the native replay below for that.

For the regional figure, install Matplotlib and run
`python -B regional/plot.py --output ../regional-figure`. This writes the
vector PDF and SVG, a PNG preview and the 48-row [source table](analysis/figure.csv).
The standard-library check also regenerates that table. Each point in
the rate-change panel is one pair, the short bar is the median, and a
hollow point marks incomplete dispatch in either arm. The p99 panel shows
medians and full ranges. The last panel groups user indices by scheduled
six-second intervals. Curves connect median per-run p50 values and marks
are offset horizontally. We used Matplotlib 3.11.0 and Python 3.12.12.

### Rebuild and replay the signed records

Use Git, Go 1.26.5 and Python with the repository dependency. The build
needs the pinned Go modules in cache or access to Go module downloads.
Supply an unused, short cache path outside the checkout and sync folders.
Here `../dkt-build` is an example. The build checks the pinned upstream
module, source patches, tests and executable hashes. It builds Linux/amd64
targets and, on Windows/amd64, Windows controller programs as well.

```text
python -m pip install -r requirements.txt
python -B -X utf8 regional/kit/wan/build.py ../dkt-build
python -B -X utf8 regional/verify.py --cache ../dkt-build
```

The last command uses only the local cache and saved data. It verifies
the native block and commit records, runs the recovery and application
checks and compares every regenerated suite report byte for byte.
The recorded **deployment controller** ran on the fifth Linux
machine in Beijing, which also sent requests and observed inclusions.
All five plans identify Linux/amd64 for both controller and target.
The **offline rebuild and replay** were checked separately on Windows x64
using Python 3.12.14, cryptography 50.0.2 and Go 1.26.5. The offline
Windows programs never carried the timed client traffic.

## What was measured

| Suite | Runs | Scope |
| --- | ---: | --- |
| preflight | 2 | T baseline and one rotation |
| low | 4 | One eight-second check per arm at 8 requests/s |
| recovery | 33 | T fault and control cases, including two quorum restarts and one rolling sequence |
| locks | 6 | Further repetitions of the competing-block case |
| long | 48 | Four arms, three rates, four matched repetitions, 24 seconds each |

All 93 runs use the same pinned Linux build per program. Only the last 48
enter the performance comparison. There were four equal-power validators,
two in Beijing and one each in Shanghai and Shenzhen, with a separate
Beijing sender and observer. Each machine had four vCPUs and 8 GiB RAM.
The [role-level platform record](audit/platform.json) and [path measurements](audit/links.csv)
describe this placement. After the campaign a separate TCP check on each
of 16 directed paths measured connection setup, the first echo, 16 warm
32-byte echoes and one 4 MiB transfer. The transfer includes the receiver's
digest acknowledgment. It does not estimate link capacity. The original
host-specific program digest is retained in [links.json](audit/links.json)
as provenance. The host-specific script and addresses are excluded.

**P** uses stock CometBFT v0.39.3 and an opaque-payload control.
**A** uses that engine with the claim application. **D** also changes
round-zero proposer selection. **T** adds certified round changes and
persistent signing and recovery state. All use the same 727-byte user
inputs within a matched repetition. Only validator 1 receives submissions.
The independent client uses 32 serial lanes. A late reply can keep its
lane busy past the send cutoff.

| Target/s | P by/s | T by/s | Paired T vs P | P p99 (ms) | T p99 (ms) | Full sends P, T |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 64 | 62.50 | 62.73 | +0.33% | 636 | 691 | 4/4, 4/4 |
| 256 | 250.56 | 249.81 | −0.66% | 598 | 841 | 4/4, 4/4 |
| 512 | 504.1 | 474.9 | −5.76% | 606 | 1,958 | 4/4, 2/4 |

By/s counts user requests first seen in a block before the cutoff, divided
by 24. Latency runs from actual dispatch to first observed inclusion,
including up to 25 seconds of follow-up. Each p99 is a nearest-rank
quantile of observed requests within one run. Table entries are medians
across four runs. The percentage is the median of four within-pair relative
changes. It cannot be recovered by dividing the two medians. None of these
rates is an estimate of sustained capacity.

At 512/s, P had 2,661 more in-window observations than T across the four
runs. T sent 70 fewer requests and had 2,591 more first observations after
the cutoff. All 49,082 T sends were seen, 279 after a delay of at least
two seconds. T's first and last scheduled quarters had median per-run
p50 values of 619 and 1,364 ms. This increase occurred in all four runs,
including both full sends. All 3,524 checked timed blocks decided in round
zero. The timing comparison does not price an active timeout exchange or
isolate the cost of a disk flush. [Follow-up accounting](analysis/follow-up.csv)
shows why unmatched end times distort cumulative write counters.

In the main recovery suite, 437 of 565 matched proof replies crossed
regions. All 12 directed validator pairs supplied a reply. The lock case
and its six repetitions recovered the original vote despite a competing
block. Both stopped quorums decided height 5 before the fourth validator
returned. These are process restarts on retained disks. The evidence does
not establish progress after losing a region or a disk.

## Find the evidence

* [results](results) contains the original machine-readable plans, public
  input and block records, agent summaries and transport receipts. Each
  directory corresponds to one schedule. The directory suffix identifies
  the run group. Source-side launcher logs are excluded.
* [reports](reports) contains signed-record audit summaries and performance
  tables. [recount](recount) gives the independent request, timing, fault,
  proof and matched-pair ledger. [analysis](analysis) reconciles the cutoff,
  follow-up and paired comparisons. Use [long-exceptions.csv](recount/long-exceptions.csv)
  for the input indices and predecessor replies behind the 376 missed sends.
* [kit/wan](kit/wan) contains the controller, deployment agent, schedule,
  replay and reporting code. [kit/relay](kit/relay) carries the proof and
  RPC paths over mutually authenticated TLS. Native P2P remains separate.
  [kit/lab](kit/lab) holds the isolated Linux test harness included in the
  driver fingerprints. Its local addresses are fixtures.
* Role names, per-session host digests, public keys, certificate fingerprints
  and signatures are retained for verification. No live inventory, cloud
  resource IDs, management configuration, signer directories, private keys,
  account records, machine IDs or raw system logs are required. The reported
  location, host clocks and underlying devices are experimental metadata.

## Optional fresh runs

These commands are separate from the saved checks. Plan validation does
not contact hosts. Omitting an inventory selects loopback and cannot
reproduce regional timing.

```text
python -B regional/kit/wan/run5.py --cache ../dkt-build --output ../trial-new --suite preflight --plan-only
```

To run on dedicated test hosts, use five disposable x86-64 Linux machines
with non-root Python 3.11+ accounts, an executable private temporary
directory and individually pinned SSH host keys. Provide a **private**
JSON inventory with one top-level member `roles`. Its keys are `v1`, `v2`,
`v3`, `v4` and `loadgen`. Each entry has `ip` (distinct routed RFC 1918 IPv4),
`ssh` (distinct local SSH alias) and `region` (respectively `beijing`,
`beijing`, `shanghai`, `shenzhen`, `beijing`). Restrict TCP 26656 and
27659 to the validators and TCP 27657 to the sender on the private network.
The application and native RPC endpoints stay on loopback. Use an
isolated lab only. The controller generates ephemeral keys and deliberately
stops test processes during recovery cases.

Add `--inventory PATH --ssh-config PATH` to the plan check. Once the
inventory is validated, omit `--plan-only` for a fresh run. Use a new
output path for each suite in the table, in order. For each output, run
`python -B regional/kit/wan/report.py --cache ../dkt-build OUTPUT NEW_REPORT`.
Host provisioning and billing are outside these scripts. Keep private
configuration and fresh unscreened runs out of source control.

