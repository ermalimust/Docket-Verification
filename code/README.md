# Docket | Verification notes

This folder contains a research copy. The historical base release is separate. All measurements are local unless explicitly labeled as archived. No existing deployment or account is required for the self-contained checks.

## Start with the certified CometBFT results

See [code/final/README.md](final/README.md) from the extracted archive
for the frozen validator, crash schedules, four-arm load study and G/L
measurements in the paper and S8. The corresponding runs are under
`evidence/recovery3` and `evidence/final`. Build inputs for these studies
are included. No historical release ZIP is needed for them.

## Start with the saved data

Start at the archive root, one directory above this file. In that directory run the following command with Python 3.12.14, cryptography 50.0.2 and Node.js 24.13.1, or compatible versions.

~~~text
python -X utf8 -B tools/verify_saved.py --node
~~~

Omit `--node` for a Python-only audit. The checker validates the archive manifest when present, verifies the recorded build fingerprints and uses a temporary copy to recompute the paired, engine, client, restart and diagnostic tables. It never edits the saved evidence. With Node.js, the optional stage also generates its own signed decisions for a 1,191-height local store, including one certified timeout. It injects a rename error on all five attempts at height 1,190, then checks two reopens and one further commit. This single-writer fixture uses fresh in-memory keys and an empty OS temporary directory. It opens no sockets and adds no measurements to the primary recovery trials. It needs no historical inputs. For historical summaries, signatures cannot be reproduced from hashes. The additional public journals allow direct replay as described below. Re-executing the tests uses new local test identities or the release's deterministic test fixtures.

The report directory and the verification archive have the same relative paths for `code`, `tools` and `evidence`. File fingerprints are SHA-256 digests used to check copy fidelity. They are not an external attestation.


## Review of service and recovery

The experiments below use the unchanged G replica, loopback ports and public test histories. They need only the unpacked verification archive, Python and Node. The standard checker rebuilds 29 outputs, including `evidence/tables/reaudit.json`. Its Python stage validates the program hashes, regenerates the integer trajectories, checks the clocks and stored observations where available, joins the earlier 312,400 submissions to proposing recipients, reconstructs the CometBFT weight strata and checks corrected regional units. The regional CSV is an archived input. It is not counted among the 29 regenerated outputs.

With `--node` the checker additionally reopens 350 journals across 74 runs in isolated directories. It verifies proposal signatures, work admissions, timeout certificates, distinct matching commit signers, all intermediate state roots and the terminal state. The 14,034 local records cover 2,028 heights at four replicas and 846 heights at seven replicas. They include 53,946 commit-vote records and 2,024 copies of 452 timeout certificates. A copied vote at two replicas is not a second independent vote. The public journals of the four new groups are included. The earlier aggregate traces do not provide all underlying signatures. The tests give no guarantee for an uncommitted lock, an interrupted local timeout signature, power loss or a separate host's recovery path.

| New directory | Runs | Height records per run | Scope |
|---|---:|---|---|
| `evidence/carry` | 30 | 15 | Three genesis sets with and without a signed credit. Compare the first successful run after 0, 1, 2, 4 and 8 certified cycles. |
| `evidence/slots` | 8 | 24 | Four matched pairs. One low-weight member either proposes normally or withholds its proposals and keeps voting. |
| `evidence/visibility` | 18 | 14 or 140 | Three sets, two caps, three delivery sets, no competing work after setup. The tagged request is delivered just after the third unit-weight win following activation. |
| `evidence/success` | 18 | 51, 47 or 43 | Six sets of seven validators, all six orders. Each arm uses seven setup heights and four periods of eleven charged assignments. Two high-weight members keep 24 of 44 assignments as zero, one or two other proposers fall silent. |

To repeat the process trials, choose a fresh local destination for each command. Keep the system temporary directory outside cloud sync. Start only one campaign at a time. Commands use IPv4 loopback ports 19351–19354, 19361–19364, 19371–19374 and 19371–19377 respectively. The last two share ports. The drivers generate fresh signing identities. Tie orders, roots, individual signatures, rejected late messages and the last digits of timings can differ. The analytical comparisons use the same order within each matched group, with the configuration-dependent tie order recalculated when the cap changes. These controlled trials are about scheduling and block counts.

```text
python -X utf8 -B code/carry.py NEW_CARRY_OUTPUT
python -X utf8 -B code/slots.py NEW_SLOTS_OUTPUT
python -X utf8 -B code/visibility.py NEW_VISIBILITY_OUTPUT
python -X utf8 -B code/success.py NEW_SEVEN_OUTPUT
```

Each destination contains a design with source fingerprints, a record index and one gzip-compressed JSON object per execution. Each object contains the public genesis, observations and signed decision journals. The drivers refuse existing output directories. The `--pilot` option is for smoke tests only. Do not replace the archival observations with new ones. To check fresh trials, use a disposable copy with each new output as the corresponding input to the `carry`, `slots`, `visibility` or `seven_member` function in `tools/check_reaudit.py`. The CLI `node code/verify_carry.mjs` replays all four groups from the unpacked locations. Check the manifest on the unaltered archive before comparing new traces separately.

In the seven-member triples, the same genesis, tie order and signed work were used within a triple. With the two high weights fixed at 3 and five others at 1, the successful denominators were 44, 40 and 36. Each arm had 24 successes for the high pair. The two members in the last condition still vote. All rates of omission were set by the driver. The successful-share limit needs a nonempty outside set with sufficiently few failed choices. It does not follow from a fault budget alone.

The integer tests in `tools/check_reaudit.py` check the finite share inequalities before logarithmic relaxation. They use twelve ordered disjoint pairs at each of 162,000 small prefixes, 4,000 longer paths with 64 steps each and 3,000 nonzero starting vectors with 40 steps each. The fixed two-tier construction is checked over 4,320 parameter and tie-order combinations. The four-member offset example checks all 24 tie orders. These are arithmetic trajectories, separate from the process trials.

An additional input, `evidence/archive_scope.json`, retains the five legacy recovery checks, three separately sampled endurance checkpoints and telemetry inputs. `python -B tools/archive_scope.py --archive PATH_TO_ORIGINAL_ZIP` verifies the extract against the pinned release if available. It makes no change to the original. Regional attempts are dispatches, not acknowledgments. The monitor can allow late tracer launches. The archived Mibit/s and cap fractions require the factor 1.048576 for decimal Mbit/s units. The plotting script applies this factor without changing the source CSV.

## Standalone Windows check

The optional Windows demonstration runs four-process checks using Python,
Node.js and files from this verification package. Use a local OS temporary folder outside cloud synchronization and
run the tests serially. The bundled public identities are deterministic
test fixtures. They are unsuitable for actual use. The demonstration
uses the loopback ports 19241 through 19244. It reuses the bundled public
test fixture generator, creates its own isolated directory and private
control token, and never opens an existing node directory.

~~~text
python -X utf8 -B tools/live_windows.py
~~~

The gate loaded by one temporary process pauses immediately before the
selected event. The driver then opens a read-only handle that denies write
sharing, and releases the gate. The append calls the ordinary filesystem
implementation. For the snapshot case, a read-only handle denies delete
sharing instead. The program never injects a fabricated error code in these
tests. There is a separate synthetic injection suite for precise failures
at other points. The demonstration includes one expected stale recovery
under the first revision, shown as `stale`. That node is stopped without
allowing the next drive. `--repeats 3` repeats the five scenarios three times.


## Historical prototype comparisons in S3--S6 and S9

The original release O stays outside this package. In this directory the two
revisions have different purposes.

- `code/experiments` is R. It is frozen at the first storage repair used for
  the 464 pairs, the 30 short and eight longer client pairs, and the startup
  measurements. Use it to reproduce those numbers.
- `code/guarded/experiments` is G. Use G for further local research tests.
  This standalone tree adds an error path for event appends to the same
  decision store. Ten of the eleven modules are unchanged. The separate
  incremental patch is `audit/event_guard.patch`. In a clean test copy the
  original patch rebuilds R and applying the incremental patch to R gives G.
  The two local file manifests record the exact source bytes. Do not apply
  either patch to a running installation.

An unavailable observation stream must not prevent an attempt to journal a
quorum decision. G attempts that independent write even on a failed DECIDED
append and then withholds readiness. An ambiguous COMMITTED append also
stops participation. An intact line is recognized during replay. A missing
line can be regenerated once. A torn stream blocks automatic startup.
The tests include the case in which only the event file remains unwritable
throughout the rest of the process. Neither a complete loss of independent
storage nor absence of a host signing record is repaired by this change.

The follow-up drivers take the pinned archive and project structure described
below. In the example, `revision` is the unpacked verification package. Run
the following serially. Use the command for each of the six job names. Their
stdout is recorded separately in `evidence/guarded`. The 42 event trials
are in `evidence/event_io.ndjson`. Every fault-injected script runs in an
isolated copy. No performance run contains an injected event error.

~~~text
python -X utf8 -B revision/code/event_trials.py
python -X utf8 -B revision/code/guarded_tests.py smoke
python -X utf8 -B revision/code/guarded_tests.py storage
python -X utf8 -B revision/code/guarded_tests.py clean
python -X utf8 -B revision/code/guarded_tests.py faults
python -X utf8 -B revision/code/guarded_tests.py cuts
python -X utf8 -B revision/code/guarded_tests.py longrun
python -X utf8 -B revision/code/triples.py D:/docket-lab/triples
~~~

The extra performance design is separate from the main measurements.
Each of five workloads uses all six orders of O, R, G once, with common
inputs and configuration within each triple. In the saved data the labels
are `old`, `new`, `guard`. Only a subset of the original protocols is repeated.
The four-process historical test compares every replica-height to the
original and records run summaries. The seven-process tests use fresh
fixtures per triple and save per-height traces for fixed batch tests and
per-request, per-block observations for open-loop tests. Each rate is based
on its own observation window. A paired percentage is calculated within
a triple before taking the median. The independent unit is the triple.

The `--pilot` option uses a reduced design, a separate directory and no
historical timing. The `--resume` option checks the entire design and the
completed prefix. Preserve the failure file if a triple must be repeated.
Check the saved observations using `tools/check_guarded.py` in a copy.


## What changed

- `code/experiments/code/bft_prototype/replica.mjs` filters votes against the proposal and predecessor, invokes storage before making the decision visible locally, and clears timers and declines further participation on persistent storage failure. A status reply carries readiness and separate journal and image heights. Read the readiness flag. A status HTTP 200 alone is insufficient. An unavailable replica refuses driving with 503.
- `checkpoint.mjs` appends one signed decision with its proposal and distinct matching commit votes, synchronizes the log, flushes a staging image, replaces the snapshot, and checks the installed bytes. The waits after a retryable rename error are 10, 20, 40 and 80 ms. Restart replays from the configured genesis, verifies the journal, checks the image and event history, materializes missing or stale images if supported, and flags reconstructed commit events. A staged file by itself is never authoritative.
- Three test runners close the parent's copies of redirected file handles. The network authentication, canonical encoding and reference-model code are identical to the release. See `audit/implementation.patch` and `audit/implementation.json`. The patch has been applied to new files under a temporary directory and all eleven resulting file digests were checked.
- The corrected campaign counts and aligned latency samples are implemented in `matrix.py` and `matrix.mjs`, which prepare isolated test drivers. The previous campaign scripts inside the historic archive remain unchanged. Run the supplied drivers in place of invoking the old runners in an existing experiment tree.

## Decision storage limits of R and G

This is a fixed-membership, single-writer, trusted-storage prototype. It requires a compatible native signing and lock state, no rollback of the whole directory and a known public genesis. Do not use it to restart an existing validator from a pre-journal image. A valid old snapshot can still be stale. A missing decision, torn journal, mismatched prefix or unverifiable application evidence requires reconciliation. Keep the original inputs offline and immutable. No procedure in this package authorizes participation on a live network.

`repair.py` handles only the narrow case in which a complete local DECIDED event identifies exactly one missing final decision and a peer has an independently verifiable signed quorum. It writes a new, separate candidate only after replay and a second check. Use only public genesis state and offline copies of these test artifacts. Never pass a configuration containing a private key. The parent of the output must exist, have a single writer and be outside the input trees. The normal regression suite exercises this interface automatically.

~~~text
python -X utf8 -B code/repair.py --genesis PUBLIC_GENESIS.json --local LOCAL_COPY --peer-journal PEER_COPY/decisions.ndjson --identity v1 --out NEW_PARENT/checked
~~~

The repaired candidate cannot restore an unfinished lock, an unsent vote, a missing local decision record, a whole-directory rollback or a live host's view. Device power loss, simultaneous writers, log compaction, remote catch-up and validator-set transitions need separate engineering and proof. Measurements count checked application decisions.

## Re-execution in a clean laboratory

For the historical comparisons, the original release package and manifest are independent inputs. They are deliberately excluded from this archive. The release SHA-256 is

~~~text
d0b6c86c6f9412195bd1c816fcbcb15dcd308ff083fb6f2bd15914abd76c3c1f
~~~

Start in a clean Windows project directory with the following layout. The example uses `revision` for the unpacked verification folder. The historical scripts retain their relative input labels to preserve their recorded checksums. No path under an existing node should be used.

~~~text
project/
  xuzhe-TDSC_260810_[expri]/
    release/reproducibility/Docket_Reproducibility_Package.zip
    experiments/manifests/REPRODUCIBILITY_MANIFEST.sha256
  revision/
    code/
    tools/
    evidence/
    audit/
~~~

The manifest is also present inside the pinned zip. From `project`, use the following commands one at a time. Choose fresh, short, nonsynchronized output directories under `D:/docket-lab` or replace that prefix with another empty local location. The helper scripts use the platform's temporary directory for execution. Keep it outside OneDrive. A 64-bit Windows host and a Windows filesystem are needed for file-sharing tests. Other platforms can exhibit different rename behavior. Python and Node.js suffice for the prototype. Git is required for checking patches and preparing Go controls. All clusters bind loopback, use fresh test directories, and shut down after each case. Ports must be available and tests must run serially. A full matrix takes many hours.

~~~text
python -X utf8 -B revision/code/baseline1190.py --single
python -X utf8 -B revision/code/regress.py smoke
python -X utf8 -B revision/code/regress.py clean
python -X utf8 -B revision/code/regress.py faults
python -X utf8 -B revision/code/regress.py storage
python -X utf8 -B revision/code/regress.py pairs
python -X utf8 -B revision/code/regress.py longrun
python -X utf8 -B revision/code/crash.py
python -X utf8 -B revision/code/restart_cost.py
python -X utf8 -B revision/code/storage_cost.py D:/docket-lab/phases
node revision/code/semantics.mjs
node revision/tools/check_bounds.mjs
python -X utf8 -B revision/code/reference_checks.py
python -X utf8 -B revision/code/schedule.py D:/docket-lab/schedule
python -X utf8 -B revision/code/matrix.py D:/docket-lab/matrix
python -X utf8 -B revision/code/quorums.py D:/docket-lab/quorums
python -X utf8 -B revision/code/delivery.py D:/docket-lab/delivery
python -X utf8 -B revision/code/replay16.py D:/docket-lab/shift
python -X utf8 -B revision/code/clients.py D:/docket-lab/clients
python -X utf8 -B revision/code/extended.py D:/docket-lab/extended --reference D:/docket-lab/clients
python -X utf8 -B revision/code/component.py D:/docket-lab/component
~~~

Drivers without an output parameter print JSON records to stdout. Preserve stdout separately for each job. `baseline1190.py` is the earlier local reproducer, included unchanged. The old observation file is an annotated record of the completed batch. In the provided set `faults.ndjson` concatenates the smoke observation, checkpoint and restart observations without the environment records. `clean`, `storage`, `pairs` and `longrun` preserve the environment header. Startup times in these functional tests can include operating-system connection backoff. Use `startup.ndjson` and `restart_cost.py` for launch comparisons.

`matrix.py` and `clients.py` support `--pilot` and `--resume`. `extended.py` supports `--resume` and checks the short test sampler against its recorded plan. `component.py` supports `--pilot` and needs only the unpacked code and Node.js. Pilots require distinct output directories and were excluded from the tables. Resume only after checking the saved plan, using exactly the same source and completed prefix. One seven-validator attempt lost an initial TCP connection. Both arms of that incomplete attempt were excluded. Its exception record has abbreviated local file paths. The replacement pair is complete. No completed matrix pair was dropped. The observed timeout difference in the 16-node case remains in the data. `replay16.py` audits that specific historic trace before generating its own controlled comparisons. A fresh timing campaign need not time out at the same opportunity or use identical witness sets.

The optional `python -B revision/tools/history.py --all-events` repeats the read-only extraction from the archived deployment and writes reconstructed summaries to `revision/evidence/tables`. Run it in an unpacked copy. The command uses the archived CSV files and all 126 node logs. The companion command `python -B revision/tools/window_check.py` checks the documented regional cap and the two separate boundary queries. Neither command contacts a regional machine. All tools that create summary tables or figures should be run in a disposable copy to keep the distribution manifest intact.

## Earlier CometBFT controls in S5.6 and S9.5

Use Windows amd64, Go 1.26.5 and Git. A clean build needs the tagged module and pinned dependencies, either in the module cache or through a normal Go module download. On a populated cache `GOPROXY=off` allows an offline build. The build script checks tag v0.39.3, commit `49b82838fcca442b2445f76605c101609ed04130`, module sum and patch digests. An independent clean build produced byte-identical binaries in this setup. The displayed fallback version in these builds is 0.39.0. See `evidence/verify-build.json` and `evidence/Go_rebuild.txt`.

~~~text
python -X utf8 -B revision/code/comet/build.py D:/docket-lab/build
python -X utf8 -B revision/code/comet/compare.py --bin D:/docket-lab/build/bin --out D:/docket-lab/comet
python -X utf8 -B revision/code/comet/timing.py --bin D:/docket-lab/build/diag-bin --out D:/docket-lab/verification
~~~

P uses the stock engine and an opaque-payload application. A uses the stock engine with the work application. D uses the patched engine and the same work application. Cache matching concerns comparable initial rounds. The engine retains native later rounds. The separate verification cohort instruments time spent inside VerifyClaim only. The microbenchmark and live callback counts answer different questions. The 36 uninstrumented runs and 24 diagnostics are separate cohorts. None proves an improvement in general host throughput.

## Reading the evidence

| Directory or file | Independent unit and limits |
|---|---|
| `evidence/guarded` and `event_io.ndjson` | Functional rechecks of G, 15 real Windows-handle trials and a separate set of 42 injected trials of R and G. A deliberate stale counterexample is stopped before the next drive. |
| `evidence/triples` | 30 matched triples, 90 complete runs. Each workload has six independent repetitions covering all arm orders. Fixed-input traces, arrival times and observed inclusion times are preserved separately. |
| `evidence/matrix` | 464 complete old/new pairs, 928 cluster runs. Compressed CSV members carry all heights, including warm-up. The 368 short pairs include ten expected noncommits. |
| `evidence/shift` | Three new genesis configurations, each with four 64-height live arms and a 5,050-height model replay. The long replay uses its own public configuration. |
| `evidence/quorums` and `delivery` | Separate signed witness and delivery-diagnostic experiments. Their event counts cannot classify the whole primary campaign retrospectively. |
| `evidence/clients` | Target time, dispatch, acknowledgement, observed height and first observed inclusion per request. One eight-second window plus up to thirty seconds of follow-up. No cross-machine clock subtraction. |
| `evidence/extended` | Four fresh pairs at each of 100 and 200/s for 32 s with up to 45 s of follow-up. Time cohorts are by target dispatch time. Counts by fixed deadlines use actual event times. |
| `evidence/component` | Independent 400-block states with 6,400 units of credit and different record counts. Each run compares equal next inputs without a network. No keys are saved. |
| `evidence/schedule` | Five scheduling policies under two conditions. H adapts Carousel selection using coordinator-supplied signer history. W supplies the same weights without recording claims. |
| `evidence/comet` and `verification` | Per-block, per-request and cumulative application counters. The latter reflect the instrumented cohort only. |
| `evidence/phases` and `startup.ndjson` | Local storage component timings and independent four-process startup. The fsync measurement is included in the journal cost. |
| `evidence/tables` | Rebuilt summaries. The observation tables use `tools/observation_tables.py`. Paired changes are medians of within-pair differences or ratios. Observations at each height are combined before run-level summaries. |

In the component test, the unchanged reference transition is compared with a temporary control that moves two sort operations to the end of a block. The public implementation and every reported live run retain the original sorting logic. Both variants consume each key immediately. Every predecessor and every tested post-state is checked before using the timings. The isolated snapshot stage uses an ordinary write and replacement in the original control and the revised install routine with a no-op event sink. It excludes the journal and all event and metrics files. These timings do not give an end-to-end speedup prediction.

The historical batch correction uses the difference between counts at the timed endpoints. For full batches from height 21 through 320 the numerator is 299 times batch size. A pending request has an unknown outcome at the cutoff. Client latency quantiles are conditional on observation. Raw times, repeated-sample counts and clocks must be kept with the summaries.

The verification package includes analyzed data and scripts. It excludes old node directories, signing material, live endpoints, user-specific absolute paths, caches and binaries. Signed test fixtures in the pinned release are for deterministic local testing only.
