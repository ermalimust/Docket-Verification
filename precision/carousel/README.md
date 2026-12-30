# Two validators withhold proposals but keep voting

This directory supplies the records for Table V and Supplement Section S9 (Table S14). It is a separate three-region campaign. The prefix `low` means 128 requests/s, `high` means 512 requests/s. Each number identifies a new matched group of three networks. Compare policies within the same group. The 18 networks here do not enter the earlier 114, the four Work/Flat runs or the high-load Work/RR pairs.

## Quick replay

Run the following from the repository root with Python 3.11 or later. The two commands use the standard library and the bundled data. They do not contact any hosts.

~~~console
python -B precision/carousel/report.py --out ../docket-omission-tables
python -B precision/carousel/rows.py --out ../docket-omission-tables
~~~

The first command starts with the six folders in [data](data), checks the assignment and the files, reads the request and block records, and compares its recount against [evidence.json](evidence.json). The second command converts the checked evidence to table rows. Both validate their output against [results](results). Omit `--out` to check without writing.

| Output | Contents |
| --- | --- |
| [trials.csv](results/trials.csv) | One row per network, with three time windows, signed-event counts and the classification of rounds |
| [choices.csv](results/choices.csv) | Diagnostic counts by height and round from each replica’s parent view |
| [paired.csv](results/paired.csv) | Work minus each control within each group, including the two-second deadline difference in percentage points |
| [summary.csv](results/summary.csv) | Per-rate medians and ranges over the three networks for each rule |
| [main-rows.tex](results/main-rows.tex) | Six rows of Table V, grouped by offered rate |
| [supplement-rows.tex](results/supplement-rows.tex) | Eighteen rows of Table S14, grouped by fixture |
| [measures.json](results/measures.json) | Unrounded per-rule measurements used for typesetting |

Use `python -B precision/carousel/views.py` for the round-by-round Carousel diagnostic. It checks the recorded omissions and leadership disagreements against the round counts in the signed replay. The `own_leader` count is the number of replicas that chose themselves. The `unanimous_silent` flag requires all seven replicas to agree on a designated silent proposer. The endorsement and fallback rows remain separate.

## Signature and protocol checks

For an independent check of the signatures, inputs and proposer logic, use the [precision build instructions](../README.md). Use a new build directory on amd64 Windows or Linux, Python 3.11+ with `cryptography`, Go 1.26.5 and the build dependencies listed there. New builds need cached modules or access to the module sources. A complete existing output of `precision/rebuild.py` can replace the first step.

~~~console
python -B precision/rebuild.py ../docket-precision-build
python -B precision/carousel/verifiers.py ../docket-precision-build
python -B precision/carousel/check.py ../docket-precision-build/checks --output ../docket-signed-check.json
~~~

The build checks the recorded executables against [protocol.json](protocol.json) and creates local verifiers. The last command runs offline. It checks the input fixture, original deployment and completion receipts, block contents, commit signatures, vote signatures and recorded choices. For Carousel it reconstructs the leader from each recorded local parent view. Work's creation path and proposal charges are replayed separately. The output must match the recorded evidence for every group. The signature checks authenticate protocol messages. Timings, local views and omission events are observations of the test harness.

For a separate finite test, run `python -B precision/carousel/selector_grid.py` with Go installed. It takes the pure selector directly from the hashed Go source and compares it to an independent calculation based on the last position of each author. The grid uses all 29 subsets with at least five of seven signers, histories of up to three authors with repetitions, adjacent and skipped slots, three fixed key orders and local rounds 0, 1, 2 and 6. There are 256,998 endorser choices and 26,598 fallback choices. This test covers the selector only. The signed replay checks its integration with the recorded committees.

## Policies and placement

* **P (Stock)** runs the unmodified CometBFT v0.39.3 consensus executable. A local test signer declines designated proposals before signing.
* **C (Carousel)** uses the same application and test signer as P. [carousel.go](carousel.go) implements the election rule of [Cohen et al., Algorithm 2](https://fc22.ifca.ai/preproceedings/32.pdf#page=8) for seven equal voters, with `f=2`. Votes, locks, timeouts and finality stay with CometBFT. This comparison concerns leader selection on that host protocol.
* **T (Work)** runs the published Docket binaries with baseline 1, shared bonus 3, resolution 16 and periods of 20 blocks. All the synthetic work names the lowest address. The application checks the claims. Its existing test hook suppresses proposals before assembly in rounds 0 through 6. The verifier checks this coverage.

Algorithm 2 needs a single round index. Slot zero is genesis. The current slot is the parent decision slot plus one plus the local round. At the first height and after a skipped slot, use the slot modulo seven in ascending raw public-key order. Otherwise each replica uses its verified precommits for the parent block and decision round at first proposer lookup. Remove the last two **distinct** committed authors, stopping at genesis if needed. Choose among the remaining endorsers in raw public-key order, using the slot of the ancestor left after the walk modulo the number of candidates. This instantiates the paper's deterministic choice following the [authors' Rust selector](https://github.com/asonnino/hotstuff/blob/dd452b76ffdec636ccb11bfe3db3b2ac5761776b/consensus/src/leader.rs). The exclusion count comes from the paper. The HotStuff pipelining and certificate format of that code are specific to its host. A replica freezes its first choice per height and round. Replicas can see different signer sets.

See the [design](analysis-plan.md), [frozen order, drivers and build digests](protocol.json), [hardware](hardware.json) and [echo records](rtt.json). To verify the 12 directional medians offline, use `python -B precision/carousel/echo_rtt.py`. The five private hosts comprise four validator hosts and a client. The three arms of each group start over with identical keys, placement, genesis and signed input stream. Validator slots map to workers modulo four. Rank refers to ascending validator address, which differs from sorting by public key. Ranks 1 and 2 withhold all their proposals at heights 21–40 and keep voting. The highest address is the ingress. The measured configurations include their applications and test gates. The earlier Work/Flat comparison holds the application and gate fixed to isolate the bonus.

## Reading the columns

* `drops` counts withheld proposals (member, height, round). `rounds` sums zero-based decision rounds over heights 21–40. In each network this sum counts the rounds before the deciding rounds. `lost_with_omission`, `lost_split_without_omission` and `lost_other` partition that sum in this order. `lost_both` is a subset of the first category. Different choices or an omission can also occur in a deciding round. `divergent_rounds` counts documented disagreements among the Carousel replicas. The columns record which events occurred together. `outside_rounds` sums decision rounds of blocks observed by the ingress after warm-up and outside heights 21–40. For instance, in L1 Carousel repeated rounds outside that interval, even though all 20 heights in the interval decided in round zero. The full-injection p99 covers both types of height.
* `period_` measures the 20 commits from the ingress read of height 20 to its read of height 40. The block rate is 20 divided by the elapsed seconds. `fixed_` uses the first 32 seconds from the same start. `injection_` uses the full 144-second offer. Injection begins after the sixth commit, with up to 25 seconds of follow-up. Request cohorts use scheduled release in the respective interval.
* In `trials.csv`, `acknowledged` counts zero CheckTx codes. The other responses are `unsent` (−3), `rpc_errors` (−2), `no_reply` (−1, including unreadable transport replies), and `rejected` (positive application codes). `injection_seen` equals `acknowledged` minus `ack_unread` plus `read_no_ack`. An acknowledgment records admission. A later commit requires inclusion in a block. The cutoff concerns the ingress read.
* The two-second fraction divides timely reads since scheduled release by all scheduled requests, including any unsent and unseen ones. The p99 uses actual dispatch to first read for observed requests, with the ceiling rank. The main table takes a median across three networks at a time. The evidence files keep the individual measurements.

## Optional fresh measurements

For a fresh isolated test, use the output binaries in `../docket-precision-build/omission-linux-amd64` or the corresponding Windows directory. A local smoke trial with fresh keys and loopback networking is available via the label `local`. Use a fresh output path outside any synchronized directory.

~~~console
python -B precision/carousel/harness/measure.py ../docket-precision-build/omission-linux-amd64 ../fresh-omission --label local
~~~

For an independent five-host deployment use the [parent private inventory and SSH instructions](../deployment.md) and pass `--inventory` and `--cfg` to this directory's `harness/measure.py`. Use a fresh output directory per group, in order `low1`, `high1`, `low2`, `high2`, `low3`, `high3`. The offline checks above need no credentials, private inventories, private validator keys or cloud allocation. Keep any fresh credentials and work directories private. New measurements use fresh keys, workloads and clocks and will have their own counts.
