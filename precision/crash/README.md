# Two validators stop completely

These traces support the crash rows in Table V and Table S17. Each of six groups
uses three fresh seven-voter networks on four validator hosts and a fifth client
host in three regions. The rates are 128/s (low) and 512/s (high). Compare the
three policies **within** a group. This deployment has its own keys, timings and
fault model. The [omission study](../carousel/) kept the same two address ranks
voting. Neither study adds trials to the original 114.

## Recount the results

From the repository root with Python 3.11+ and no network connection, run

~~~console
python -B precision/crash/report.py
python -B precision/crash/echo_rtt.py
~~~

The first command reads the six groups in [data](data), checks the file receipts,
compares request and block counts with the independent signature replay in
[evidence.json](evidence.json) and verifies the outputs byte for byte.
Use `--out ../docket-crash-tables` on the first command to export to a new
directory. The second command recounts the 384 warm TCP echoes recorded before
the run. [hardware.json](hardware.json) describes the hosts by role.

* [main-rows.tex](results/main-rows.tex) contains only the crash rows. A dash
  denotes an inapplicable count of proposals deliberately withheld by active voters.
* [supplement-rows.tex](results/supplement-rows.tex) gives all 18 network rows.
* [trials.csv](results/trials.csv) gives per-run timing windows, the decision-round
  sequence, request status and response denominators. [medians.csv](results/medians.csv)
  reports medians across three networks per policy and rate.
* [paired.csv](results/paired.csv) subtracts each control from Work within each
  group. The deadline difference is in percentage points.
* [analysis-plan.md](analysis-plan.md) defines the clocks and denominators.
  Block rates use reads of heights 20 and 40. The equal-time interval starts at
  the read of height 20. The 144 s injection includes warm traffic before failure.
  A request's deadline runs from its scheduled time. The p99 in the paper runs
  from actual dispatch to first read, among observed requests. The CSV also
  gives p99 from the scheduled time. Neither definition imputes missing reads.

## Verify inputs, signatures and choices

Use the [precision build instructions](../README.md). Start from a new output
directory on Windows or Linux amd64 with the recorded Go 1.26.5 toolchain,
Python 3.11+ and `cryptography`. The build needs the module sources in cache
or network access. The evidence pass runs locally. On Windows use a short path.

~~~console
python -B precision/rebuild.py ../crash-build
python -B precision/crash/verifiers.py ../crash-build
python -B precision/crash/check.py ../crash-build/checks
~~~

The second command uses the native and Docket programs from the first build.
It builds the [Carousel selector](../carousel/carousel.go) and [startup
signer](warmup.go), runs the selector tests and checks the executable hashes
in [protocol.json](protocol.json). Use a new output directory for these
builds. The last command recomputes signed input identities and the application
state, checks native block parts and commits, verifies the signed votes and
checks the recorded Carousel views and Docket charges. It compares all 18
rows to the saved evidence. The application replay in [live_schedule.py](live_schedule.py)
uses the common verifier and checks five surviving peer reports against the
unchanged seven-member voting set.

## Fault boundary and records

The three policies use fresh copies of the same genesis and input stream
within a group. P is stock CometBFT v0.39.3, C ports the Carousel Algorithm 2
leader rule to the same host, and T is Docket with all credit assigned to the
lowest address. The client is separate from the ingress validator. The startup
signer holds the first proposal at height 7 for P and C until the client is
ready. Work uses its built-in startup barrier. All three start traffic after
height 6. The first two addresses stop after observing commit 20. The issuer's
stream continues to credit the first address. The two crashes remove all
processes of the selected validators, including their applications and any
separate signing processes. Host machines and co-located validators remain up.

Each Linux exit code of -9 records a process killed by SIGKILL. The receipts
give local monitor durations, last signing heights and the observed block hash.
There is no common timestamp for both kills. The process log supplies evidence
for the injection. The commits separately establish which five signatures
are present after the cut. A zero-based decision round is counted once per
height. Only Work has a persistent charge sequence. A recorded leader view
is local to the reporting voter. [check.py](check.py) reproduces the choices
from endorsement sets, recent authors and fallback order.

The [harness](harness) is for disposable experiments with test-only keys.
Recount and verification require no cloud credentials or private keys.
The released data contain synthetic signed requests, the public genesis,
consensus records, process-status receipts and anonymous placement. Private
addresses, credentials, machine identifiers, raw deployment logs and node
key files are excluded.
