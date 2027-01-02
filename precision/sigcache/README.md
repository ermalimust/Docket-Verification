# Replaying the signature-cache experiment

This directory contains the application overlay, the Linux experiment driver, the signed workload fixtures, all 36 recorded runs and their summaries. It is a separate follow-up to the [Docket baseline](https://github.com/ermalimust/Docket-Verification/tree/6b92b7c1dce1039505ffa92292ab0c584f48759d). The linked commit supplies the base build. The cache changes and new measurements are in this folder.

## Offline results

Use Python 3.11 or later. Run these commands in precision/sigcache. The first four commands use only the standard library.

    python -B table.py
    python -B report.py
    python -B audit.py
    python -B echo_rtt.py

The first command prints Table S19 from the run-level records and gives paired ranges. The second command reconstructs five CSVs from tables/detail.json and checks byte equality. The third reads the compressed run records, checks their digests, recomputes timings with integer arithmetic and checks the four validators' counters. The fourth verifies the measurement program and summarizes the 384 warm TCP round trips.

For full replay, use a Python environment with cryptography and a new output path. One worker is the low-memory choice. Two workers were used for validation. No server, signing key or cloud account is needed.

    python -B check.py --workers 2 --write replayed
    python -B -c "import table; print(table.rows(table.Path('replayed'))[0])"

The verifier regenerates each complete signed fixture from the compact input, checks its SHA-256 and Ed25519 signatures, verifies the original sender digest, derives the schedule, and rechecks all run and counter records. For independent Go verification of the encoded blocks and commit evidence, supply the platform directory from the pinned build. On Linux use linux-amd64 in place of windows-amd64.

    python -B check.py --workers 2 --bin ../../../precision-build/windows-amd64 --write native-replay

The native pass checks 6,245 blocks and 24,438 commit signatures. Python alone checks the application and measurement data. Use a fresh output directory for each invocation. The five CSVs should match tables/. The commit signature count in summary.json requires the native pass.

## Who created the blocks? (Section VII-I and Supplement S14)

    python -B creators.py

For each signed workload the worker is the unique address named three times in the six-claim cycle. The script checks every recorded author against the block header, includes all first ingress reads from time zero through the end of injection and counts each height once. It includes the initially equal period and excludes follow-up. The post-height-20 columns give a separate sensitivity check. Groups run in the same order within each arm. Divide pooled counts by 288 seconds at the lower two offers or 96 seconds at the higher two. A shared request can appear in anyone's block. The final column counts reads of such requests naming the worker independently of who created the block.

Caching is off by default. Reuse is a deployment option for repeated checks of identical signatures. For the matched 96-second runs, the worker created 253 vs 217 blocks with caching vs Stock at 1,024 requests/s and 191 vs 215 at 1,536/s. For the corresponding uncached Work arm the counts were 156 and 54. All three comparisons have the same sign within each rate. The 32-second runs at the upper two offers describe bursts.

## Rebuilding the application

Check out the pinned revision into a separate directory. Use the GitHub project's documented dependencies, including Go 1.26.5 for binary matching. From the repository root run the following command once.

    python -B precision/rebuild.py ../precision-build

From precision/sigcache, with the repository and precision-build as sibling directories, run the following commands.

    python -B build.py ../.. ../../../precision-build ../../../cache-linux linux
    python -B build.py ../.. ../../../precision-build ../../../cache-windows windows

The script applies the six Go files under overlay/ to a temporary copy of the integration module, runs both package test suites and checks the exact executable digests in protocol.json. Both target sets were rebuilt and matched. The consensus binaries, generators and sender retain the overload baseline's hashes. Only the ABCI application binary changes. The protocol, existing base tree and earlier result sets remain intact.

In the application, --signature-cache opts into a 32,768-entry FIFO. --signature-profile emits cumulative per-height counters. Work uses profiling in both arms. Each process begins with an empty cache. The only reusable result is a successful Ed25519 predicate for the same public key, canonical message bytes and signature. A message over 1,024 signed bytes bypasses reuse. Context, expiry, content commitment, amount, eligibility, duplicates and committed state continue to be checked. Loss of cached results only requires fresh verification.

For a fresh local run with newly generated keys, use the matching platform binaries and an empty output path. This is optional and does not reproduce the network timing of three regions.

    python -B harness/measure.py ../../../cache-windows NEW_RUN --label load1024

The regional plan uses four validators on separate hosts, two in Beijing, one in Shanghai and one in Shenzhen, plus a Beijing client. The host inventory and private credentials are excluded. Each process ran on a dedicated validator host or the client host as appropriate. The five hosts used Ubuntu 24.04 and 4 vCPUs with 8 GiB each.

## Reading the results

* P is Stock, the original engine and reference application. W is Work with verification on every call. C is the same Work binary with signature caching. Compare C and W to isolate this change. Each triplet shares a genesis and a signed fixture. Conditions rotate over the three positions. A new issuer is generated per triplet.
* Four offers each have three independent matched triplets. Each offer uses 96 seconds at 1,024 or 1,536 requests/s and 32 seconds at 2,048 or 4,096. Each run has up to 25 seconds of follow-up. All offers use synthetic, valid work claims in a 3:1:1:1 mix. These clean trials measure performance with no injected faults.
* trials.csv reports every run. read_s counts requests first observed by the end of injection, divided by the duration. post_pct and plan_pct use the actual dispatch and planned clocks respectively. Both percentages divide by all scheduled requests, including unsent and unseen ones. lag_ms_99 and scheduled_ms_99 use the nearest rank only among observed requests. Unseen requests receive no invented delay.
* levels.csv reports each condition's median of three runs. A run is stressed if both read_pct and post_pct are strictly below 95%. A condition crosses the operational threshold at an offer with at least two stressed runs. The separate pass96 gate also tests read rate over seconds 24–96, backlog slope, median delay drift and eventual delivery. The shorter offers have no pass96 value.
* matched.csv calculates a difference or percentage within each matched triplet. paired_ranges.csv summarizes those differences. Percentages from medians of paired differences may differ from ratios of displayed medians.
* validators.csv gives one row per validator and callback class through the last common captured height, including warm-up and follow-up. Entries and evictions describe the whole cache and repeat on each phase row. Count those once per replica. Calls minus Hits counts actual signature verifications. Divide by the total Final calls in a run for comparisons per replica and finalized claim. A hit fraction has Calls as the denominator. The number of predicate calls can change with batching and CheckTx rechecks. Recorded Nanos covers the predicate, lookup and insertion inside the cache lock, excluding lock acquisition, all state checks and other processing. It measures elapsed time, not CPU consumption.
* protocol.json pins the allocation order and hashes, records.json pins all 68 public evidence files, and base.json pins the sender build and native replay checker. The source under overlay/ is the applied implementation. None of these files contains a cloud login or a private signing key.
