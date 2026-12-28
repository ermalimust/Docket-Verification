# Repeating the local measurements

This directory adds a repeat of the single-host pressure experiment and the height-one callback measurement. The protocol, regional observations and original local observations in the [parent study](../README.md) are unchanged. Commit [342e0ebee1dd](https://github.com/ermalimust/Docket-Verification/tree/342e0ebee1ddb858e2f2ce127b82836a5c98c254/precision) records the original study before this local repeat.

## Recount from the repository root

~~~text
python -B precision/repeat/verify_local.py
~~~

With Python 3.11 or newer, the standard library suffices. [verify_local.py](verify_local.py) independently recounts both sets of sender records and block reads and compares the results with the two native replay summaries. It also checks the two callback sessions, the fixed-address examples from the 12 complete regional periods, the reported within-group delay comparisons and the arithmetic of the two service bounds. To verify the native signatures and regenerate the testnet configuration, follow the [build instructions](../README.md) first, then run

~~~text
python -B precision/repeat/verify_local.py --build ../docket-precision-build
~~~

The extra argument designates the output of [rebuild.py](../rebuild.py). The check uses the platform-specific offline programs and the project's Python dependencies. It generates testnet files in a temporary directory and starts no servers. New measurements are unnecessary to verify these records.

## Reading the two sessions together

Each pair below uses the original group order. Deadline percentages count all scheduled requests, including unsent requests. The separate callback measurement reports the median of nine validation times.

| Measurement | Initial | Repeat |
| --- | --- | --- |
| 512 claims, ProcessProposal | 113.30 ms | 31.39 ms |
| Work at 512/s, read within two seconds | 66.82%, 46.26% | 100%, 100% |
| Validate at 1,024/s, read within two seconds | 7.60%, 99.72% | 100%, 100% |
| Work at 1,024/s, read within two seconds | 4.31%, 3.54% | 100%, 100% |
| Work at 2,048/s, read within two seconds | 0.75%, 6.98% | 4.49%, 5.27% |

Stock met every deadline at 2,048/s in both sessions. At 4,096/s all three engines missed deadlines in both sessions. Background activity was uncontrolled, and no regional test was repeated. These measurements do not establish a causal effect of monitoring or an estimate of steady capacity.

## What changed between the two local sessions

* The original [pressure records](../data/pressure/) and [callback samples](../results/timing.json) remain available. The [new records](data/) and [new samples](timing.json) are separate. The first session included routine controller monitoring. The repeat used a pre-run check instead. No study monitor sampled the host during either repeat batch.
* Before starting each batch we required a minute of system-wide CPU readings spaced one second apart, mean at most 10%, nearest-rank p95 at most 20%, AC power and at least two minutes without keyboard or pointer input. The study used Windows system times, without collecting keystrokes or application content. [The method record](method.json) contains the CPU samples for the qualifying minutes and a Boolean for the input check. It contains no user-input times. A pre-run check cannot exclude unrelated activity during measurement.
* Both pressure sessions used the same original Windows executables and five controller files, with digests checked against [the release](../release.json). The two groups reverse offer and engine order. Each group has a fresh synthetic fixture shared by the engines within the group. An independent fixture is used on repeat, so row comparisons match the design and sequence position. The signed bytes differ across sessions. The original [pressure plan](../pressure-plan.md) applies. No pressure network contributes to a regional estimate.
* Both callback sessions used Go 1.26.5, one Go processor, the same [test source](../timing.go.txt), [input](../data/local4/input-1.json.gz), [rule fixture](../data/local4/1-1-joint.json.gz) and seeded size permutation. The initial Go test binary was temporary. The repeat linked the same test again, saved its digest and ran it after the idle check. The original binary digest is unavailable. The test discards one warm-up and records nine passes at seven sizes. It does not include block propagation, a disk commit or a period settlement. None of these results identifies the marginal cost of bonus precision.

## How to read the files

[observations.csv](observations.csv) contains 24 initial and 24 repeated networks. Group 1 used 512, 2,048, 1,024 and 4,096 requests per second, with 24 seconds of injection for each. Group 2 reversed the full list of 12 conditions. Each table row identifies the group, offer, engine and session. Read rate uses the common injection cutoff. Conditional p99 counts observed requests and starts at dispatch. Deadline attainment uses every scheduled request and starts at scheduled release. Missing reads are classified by their response, with a separate category for undispatched offers.

The [new native replay summary](replay.json) complements the [original](../results/pressure.json). The [joint summary](summary.json) partitions missing requests, reports medians and ranges for each callback and recomputes selected scheduling examples and comparisons from the untouched regional tables. Paired differences use the original microsecond values before rounding.

## Restart configuration

The [configuration check](check_config.py) and [record](config.json) use the frozen testnet writers. The measured launcher creates its files with the native writer. We checked the modified writer as well. The original testnet directories were disposable. The check reconstructs the files from the exact programs and launcher.

The experimental release uses [v0.39.3's default](https://github.com/cometbft/cometbft/blob/v0.39.3/config/config.go#L1198-L1205) with adaptive block sync off. With regular block sync enabled, [consensus waits](https://github.com/cometbft/cometbft/blob/v0.39.3/node/node.go#L394-L409) for the handoff. The [native handoff](https://github.com/cometbft/cometbft/blob/v0.39.3/blocksync/reactor.go#L489-L498) can ask to [skip catch-up replay](https://github.com/cometbft/cometbft/blob/v0.39.3/consensus/reactor.go#L121-L147) after installing blocks. In the [experimental fork](../period.patch), docketBegin checks the pending signing journal and forces replay at the same height. The restart barrier is a separate requirement. The evidence covers sequential handoff with the checked files. It does not test simultaneous adaptive block sync and consensus.

## Optional new timing runs

Use the existing pressure and timing plans to generate fresh data. In an idle, isolated workspace on the same operating system, set BUILD to the actual build path. Use a new output directory and an unused JSON filename. The procedure creates synthetic keys and needs no cloud account.

~~~text
python -B precision/pressure.py BUILD/windows-amd64 NEW_OUTPUT
python -B precision/timing.py --src BUILD/tree --save NEW_TIMING.json
~~~

The timing script invokes Go's test runner. Check the host before each run. The original review data are fixed observations and the measured timings will vary.
