# Checking the certified CometBFT and signed prototype results

Start at the root of the checkout or extracted archive, next to
SHA256SUMS. Use a short Windows path for live reproduction. Saved checks
can run offline. The live drivers use Windows processes and IPv4 loopback.
The recorded environment used Windows 11 x64, Python 3.12.14 with
cryptography 50.0.2, Go 1.26.5 and Node.js 24.13.1. Use Git with Go to
build, and Matplotlib with NumPy only to regenerate the chart.

## Saved results

```text
python -B -X utf8 tools/verify_saved.py --node
python -B -X utf8 code/final/check_all.py --only recovery
python -B -X utf8 code/final/check_all.py --only speed
python -B -X utf8 code/final/check_all.py --only local --node
```

The first command checks both the earlier evidence and the final results.
The remaining commands select individual checks. Omitting --node omits
the native JavaScript replay. The Python checks validate trace identity,
test schedules, recorded signatures on saved bytes, execution markers,
application roots and inclusion statistics. A native Go check below
additionally reconstructs CometBFT block identifiers and verifies
canonical commit signatures. The raw private validator files, native
write-ahead logs and ephemeral lab keys are excluded. The recorded inputs
can establish agreement on checked traces, not a general host safety result.

| Result | Input and summary under evidence/ |
|---|---|
| Frozen build | recovery3/freeze.json and recovery3/rebuilt.json |
| Confirmatory recovery | recovery3/combined.json plus final, cohort, repeat, rolling and lag inside recovery3 |
| Conflict and creation checks | recovery3/origin.json, linked by digest to the three 4_lock-conflict traces |
| Matched loads | final/main and final/long with plan.json, runs.ndjson, runs.csv, tables.json, replay.json and native.json |
| Interrupted duration study | final/long-initial with plan, attempts, collector excerpts and all complete records |
| Application calls | final/count, with stage counts and per-item ABCI records |
| Interrupted prototype series | final/local-initial with six attempts, two diagnostic excerpts and four verified records |
| Additional G and L runs | final/local with runs.csv, summary.json and the original per-peer public logs |
| Earlier attempts | Other recovery3 directories, final/pilot, final/probe and region. Kept out of confirmatory totals. |

The first setup attempt in final/before-input reached the workload
generator deadline before timing began. In final/before-collection
the first nine observations are retained. On its tenth network the
collector requested an application result before it was available.
The final collector waits for a common successor after the observation
period. This changes neither the timing window nor the validator.
Neither early attempt contributes to the timing estimates.

The first 24-second series in final/long-initial stopped after three
post-window read failures. All three were in A at 512 scheduled items/s.
Of 48 planned networks, 30 were attempted and 27 produced complete records.
The file collector_excerpt.txt contains the console lines identifying the
warm and final observed heights, child process status, failing fetch and
reported connection error. Local directory names and other console output
are omitted. No incomplete trial is assigned an observed rate.

The entire 48-network series was repeated with independent keys and
postread.py. This wrapper reuses the frozen bench.py workload and Go
sender. After the sender has exited, it closes a read connection idle for
at least two seconds and allows one retry on a transport exception. The
saved collection.ndjson contains the counts, affected methods and sender
digests. These are separate from the measured submissions and polls.
The wrapper compares all fields of the sender record before and after
collection. Replaying that comparison checks the archived projection.
The loader never mixes the two 24-second studies.

The version field T-1 within a compressed recovery object identifies the
archive format. For code identity read the build and profile entries of
plan.json. T-3 in final, cohort, repeat, rolling and lag has the same
validator, application and rule implementation. The T-3 timer-pilot is
a pre-freeze diagnostic. T-1 and T-2 campaigns and collision diagnostics
explain the earlier failures. The summary counts planned attempts before
filtering unsuccessful trials. The driver recorded a refusal on damaged
evidence as expected only if signing stopped, the signer stayed unchanged
and the original evidence was restored before continuing.

## Local reconstruction and native signature checks

Use a fresh directory outside cloud sync. Replace C:/DocketLab below with
another unused short local path if necessary. Existing directories are
refused. The build uses the included release subset in code/comet/inputs,
verifies code/comet/source.json, downloads the pinned CometBFT v0.39.3
module and Go dependencies or uses an existing Go module cache, then
applies the recorded patches in a disposable checkout. The release itself
and author directories are unnecessary for the following commands.

```text
python -B -X utf8 code/final/rebuild.py C:/DocketLab
python -B -X utf8 code/final/check_all.py --build C:/DocketLab/t --node
```

An exact binary comparison requires the recorded toolchain, platform and
source bytes. The origin checks use a separate Go test overlay and three
stored fixtures. There is no re-signing or modification of any experiment
binary. The analysis of altered message fields targets the content predicate
in isolation. The two admissible cases use previously recorded signatures.

## Repeating the network trials

Treat the commands below as separate studies. Use empty result paths.
Run one study at a time, keep the test loopback ports free and allow ample
temporary storage. Never point a driver at a production node or data folder.
The output includes new test identities. Scheduling, latencies and signer
subsets can vary with the operating system and host load.

```text
python -B code/recovery3/extended.py C:/DocketLab/t C:/DocketLab/matrix
python -B code/recovery3/cohort.py C:/DocketLab/t C:/DocketLab/cohort
python -B code/recovery3/cohort.py C:/DocketLab/t C:/DocketLab/repeat --pause-proof
python -B code/recovery3/rolling.py C:/DocketLab/t C:/DocketLab/rolling
python -B code/final/lag.py C:/DocketLab/t C:/DocketLab/lag evidence/recovery3/freeze.json
python -B code/recovery3/audit.py C:/DocketLab/matrix --native C:/DocketLab/t/bin/audit.exe --write
python -B code/recovery3/paths.py C:/DocketLab/matrix --write
python -B code/final/origin.py C:/DocketLab/t C:/DocketLab/matrix evidence/recovery3/freeze.json
```

Run audit.py and paths.py for each new campaign, substituting its path for
the matrix directory. A successful quarantine is not a successful automatic
repair. All common-outage tests stop the other f validators before stopping
the remaining q at the gated point. The stops are serial, with a shared
all-down interval before any of those q are restarted. Rolling tests use
no test gates. A return is witnessed by a later native commit signature.

```text
python -B code/final/bench.py pilot C:/DocketLab C:/DocketLab/t C:/DocketLab/t/sender.exe evidence/recovery3/freeze.json C:/DocketLab/pilot
python -B code/final/bench.py main C:/DocketLab C:/DocketLab/t C:/DocketLab/t/sender.exe evidence/recovery3/freeze.json C:/DocketLab/main
python -B code/final/postread.py run C:/DocketLab C:/DocketLab/t C:/DocketLab/t/sender.exe evidence/recovery3/freeze.json C:/DocketLab/long
python -B code/final/evaluate.py C:/DocketLab/pilot evidence/recovery3/freeze.json --write
python -B code/final/replay.py C:/DocketLab/pilot --native C:/DocketLab/t/blocks.exe --write
python -B code/final/evaluate.py C:/DocketLab/main evidence/recovery3/freeze.json --write
python -B code/final/replay.py C:/DocketLab/main --native C:/DocketLab/t/blocks.exe --write
python -B code/final/postread.py audit C:/DocketLab/long
python -B code/final/evaluate.py C:/DocketLab/long evidence/recovery3/freeze.json --write
python -B code/final/replay.py C:/DocketLab/long --native C:/DocketLab/t/blocks.exe --write
python -B code/final/report.py --root C:/DocketLab --write
python -B code/final/visits.py probe C:/DocketLab/probe --base C:/DocketLab
python -B code/final/visits.py audit C:/DocketLab/probe --write
python -B code/final/replay.py C:/DocketLab/probe --native C:/DocketLab/t/blocks.exe --write
python -B code/final/visits.py count C:/DocketLab/count --base C:/DocketLab
python -B code/final/visits.py audit C:/DocketLab/count --write
python -B code/final/replay.py C:/DocketLab/count --native C:/DocketLab/t/blocks.exe --write
python -B code/final/gl_post.py run C:/DocketLab/local --scratch C:/DocketLab/t/trials
python -B code/final/gl_post.py audit C:/DocketLab/local --node --write
```

Replays with --write
belong only in the new study directories. Use the commands without --write
to compare saved summaries. A network with missing observations remains
in the study. A generator lane that missed the deadline is recorded as -3.
An unsuccessful RPC response or application rejection is -2 or positive.
An unknown outcome is -1. Zero means a successful submission check. Only
the first observation of a distinct input in a block counts as an inclusion.
Use per-run quantiles and within-repetition differences. Aggregating client
items as independent samples would overstate precision.

To check the interrupted study by itself, use
`python -B code/final/first_long.py evidence/final/long-initial`.
It verifies the entire attempted prefix, trigger and counts. To run
the original collection method in a fresh scratch tree, use
`bench.py long` in place of `postread.py run` with another output
directory. A repeated operating system error is not guaranteed.

The optional ABCI counting application (meter.go) observes only the
laboratory fixture IDs. It invokes the unmodified work application via
CometBFT's local client. It checks that the candidate list was not clipped
and that the prepared item sequence is identical. Each selected item is
checked once during selection and once during post-state computation.
Each item in an accepted process call and a finalization is checked once.
A decoded CheckTx item is checked once, including mempool rechecks.
These are passes inferred from completed application calls, not samples of
CPU time. These runs are excluded from latency and throughput estimates.

The initial prototype collector stopped after two G exports were refused.
The last recorded event in each was a request to drive consensus that
reported "replica stopping". We have no complete journal from those two
attempts. We keep the four complete networks and the messages separately.
Check them with
`python -B code/final/first_local.py evidence/final/local-initial --node`.
The original runner is gl.py.

The full repeat uses gl_post.py. It keeps the same prototype and generator
inputs, and records when the host issues the stop command after the end of
measurement. Per replica it permits only a single final AUTO_DRIVE_ERROR
with that exact shutdown message and a timestamp between the stop command
and process exit. It records this event and checks its position. Earlier
errors, any other drive errors, persistence and timeout errors, and
inconsistent journals still invalidate a capture. Use shutdown.json for
the counts, and the shutdown field in each trial for the recorded times.

The G/L experiment uses the same target and durations with separate keys
and actual request arrivals. The G and L campaigns must be kept separate from T.
For a height rate take the difference of the two observed minimum heights
divided by measured span. A journal length includes warm-up and shutdown.
It cannot substitute for that difference.
