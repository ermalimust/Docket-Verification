# Bounded checks for period settlement and native rounds

The small models below isolate different questions. The implementation comparison covers committed application state and the validator projection used to select a proposer. The one-height model checks abstract lock, voting and recovery rules. Neither exercise establishes a refinement of the entire Go consensus engine or a time bound for a deployed network.

## Reproduction

Use Python 3.10 or later in this directory. The two commands below need only the Python standard library. They check recorded outcomes, local source fingerprints and counts including an independent enumeration of the history product. They do not execute Java or Go.

~~~text
python -B verify_models.py
python -B verify_projection.py
~~~

For full replay, install Java 17 and supply the official [TLA+ Tools 1.8.0 release](https://github.com/tlaplus/tlaplus/releases/tag/v1.8.0) file `tla2tools.jar`. Its SHA-256 digest is `660e7b331afbf57249801377f8352d12d953c838bf94e1dedd6b4c42bc6766c8`. The drivers perform no downloads. Replace `JAR` with the file path.

~~~text
python -B verify_models.py --jar JAR
~~~

For the Go comparison, let `TREE` denote a prepared copy of the period implementation containing `code/cometbft_integration` and `external/cometbft-v0.39.3`. Use the patched engine from this release. The path to a pristine upstream checkout alone will fail the subset comparison. Use Go 1.26.5 on PATH with the dependencies for both modules already present in the local module cache. Set GOPATH or GOMODCACHE in the process environment if the cache is outside the default location. Each test runs without a module proxy or workspace. The first command below checks eight implementation fingerprints. The second also reruns the paired TLC model, the Go overlays and the exact graph comparison.

~~~text
python -B verify_projection.py --src TREE
python -B verify_projection.py --src TREE --jar JAR
~~~

The Go tests use `go test -overlay`, fresh synthetic data, temporary directories and an ordinary Go build cache. They inject test files without editing the implementation. Tests run once each with caching of test outcomes disabled. Only ephemeral public key material and the normalized projections cross the process boundary. No real validator credentials, external service or network deployment are required. To create a separate record for a new build, add `--record NEWFILE` to a full run. It refuses an existing target. Inspect source changes before interpreting new results.

The checked outputs are `results.json` and `projection.json`. They omit timings, host names, local paths, identifiers and raw process logs. All text hashes use LF line endings. The recorded Java runtime was Temurin 17.0.18. TLC used one worker, seed 207, a 312 MiB maximum heap and fingerprint polynomial 0. Replaying Explore, Progress, Histories and Gap with polynomial 17 produced identical totals and outcomes. Expected counterexamples are checked by name and terminal observation. Counts for early stops describe partial searches.

## What each check establishes

| Configuration | Distinct states | Observation |
|---|---:|---|
| Explore | 177,745 | Agreement, origin, lock support, state shape, cut restoration and existence of a compatible value hold throughout the search |
| Progress | 25,884 | Under the timely-round assumptions below, three matching correct precommits are eventually produced |
| WithGuard | 16 | The controlled late fresh envelope yields no decision with an unwitnessed origin |
| GuardOff | 26 | Removing the fresh-round equality check makes the witness predicate fail at round 4 |
| Loss | 28,569 | Discarding the durable state at restart permits two distinct possible decisions by round 2 |
| Gap | 11,972 | A fixed set of ready members is reached within the permutation bound |
| Legacy | 388 | Stabilization after nil votes at the old limit admits a terminal stutter |
| Native | 390 | The same prefix followed by a timely round 129 can commit |
| Histories | 2,914 | Two independent histories preserve the authority observation, budget, resets and spent keys |
| Coupled | 68 | Assigning proposal weights to voting power makes equality fail at height 2 |
| Authors | 70 | Demanding equal creators fails at height 3 even with creation restricted to round 0 |

**These are counts of abstract states.** The mutation checks deliberately change a premise or test a stronger property. Legacy is a separate diagnostic for the earlier round limit. None of the negative outcomes reports a conflicting commit observed in the production code.

### One height and three correct voters

`DocketRounds.tla` fixes a predecessor, four equal voters and a quorum of three. Correct voters 1 to 3 follow the modeled rules. Voter 4 can complete any matching pair, equivocate or withhold. There are two possible full IDs per creation round, each tied to an author. Valid authenticated envelopes and a deterministic schedule are assumptions. Explore and Progress use rounds 0 to 3. Each ordinary round groups the prevotes of correct voters, allows a missing vote, and tracks nil separately. At least two correct prevotes are represented in an advancing round. Non-nil prevote evidence is recorded for the exact ID. A locked voter prevotes its lock when participating. A higher conflicting prevote quorum can release it. A fresh unlocked choice requires the creation round and owner to match. A relay uses a strictly earlier matching prevote quorum at or after creation.

For each possible quorum, delivery choices allow retaining a lock, clearing it or taking an evidenced lock on available bytes. A matching pair of correct non-nil precommits counts as a possible decision because voter 4 can complete the quorum. This test conservatively retains such decisions even if hidden from some correct nodes. Search continues after a possible decision to check agreement with later ones. Two distinct fresh values of the designated proposer are allowed in ordinary rounds. The reduction groups messages and omits individual network queues, signature generation, block validity computations and native catch-up. It makes no general claim of trace equivalence.

A crash can erase memory for one or all three correct voters after the modeled durable precommit step and before transmission. On recovery the main model restores the saved lock, round and vote. Restoration is a premise tested at this cut. Disk integrity, replay of individual WAL records, other crash cuts and availability of block parts remain separate obligations.

Progress adds weak fairness of the next abstract step and requires a timely compatible proposal no later than round 3. It permits an earlier uncertain prefix with the same lock and crash choices as Explore. By the timely round the proposal, block bytes and any necessary earlier proof reach all correct voters before a conflicting prevote. Incompatible lower locks are released, and all three correct voters remain available through delivery. The property asks for a common non-nil decision using those three votes alone. The existence of an eligible value in the abstraction does not prove that a real proposer has it or that an implementation delivers its proof in time.

The controlled WithGuard and GuardOff checks instead visit rounds 0 to 4 under a repeated owner. All earlier votes are nil. The final candidate bears the same author's round-0 label with no preceding non-nil proof. Comparing the two runs isolates the fresh-round check while holding the relay rule fixed.

### Scheduling and the old round ceiling

`ChoiceGap.tla` tracks counts in an arbitrary nonempty suffix of a permutation of n members with d persistently ready members. It permits all orderings, every d from 1 to n and n in {4, 7, 16}. A suffix can contain at most n − d other members, and the next permutation has at most n − d before its first ready member. At most 2(n − d) consecutive choices can therefore precede a ready one. This uses consecutive common opportunities and a fixed ready set. The model has no clocks.

`RoundCap.tla` supplies every required prior certificate in the legacy path. Delayed proposals lead to nil votes through round 128. The network becomes timely after those last nil precommits and before their wait expires. The old ceiling leaves the model in an exhausted state with 128 certificates. In the alternative transition, a responsive proposal in round 129 is allowed and succeeds under the stated timely conditions. The comparison isolates a ceiling in one constructed execution. It does not simulate all timeout or gossip behavior, and machine round counters still have finite range.

### Two committed histories and Go parity

`TwoHistories.tla` starts two independent histories from the same committee. There are four equal validators, two periods of length 2, baseline 1, shared budget 3, integer resolution 16 (initial weight 16, total bonus at most 48) and creation round 0 or 1. A short period exercises two settlement boundaries. It is below the period length needed for the inclusion corollary. Each side can submit no claim, a two-unit job for validator 1, the same job under another exact ID for validator 2, or a different three-unit job for validator 2. Previously spent submissions are filtered during preparation. Only the prepared candidate is committed. The authority observation comprises epoch, membership, validator keys, fault parameter, voting power, quorum and rule identities. Dynamic locks and creators can differ.

Each history has eight input choices per height. Breadth-first expansion gives 8 + 64 + 512 + 4,096 = 4,680 input extensions. The application overlay runs real policy issuance and selection, proposal preparation, processing, finalization, commit and reopening from the journal at each extension. It checks that no validator or consensus-parameter update is emitted, the live committed image remains unchanged until commit, reopening reproduces the digest and state, and spent identities stay ineligible. The consensus overlay applies `State.docketProjection` to all 4,680 picks, checking the selected proposer, priorities, native addresses, public keys, voting powers, total power, committee hash and unchanged input committee. A synthetic predecessor identifier replaces real block production. Constant rule identities and equal voting power are explicit conditions of the model. The Go test does not prove that consensus and recovery implement those rules in all executions.

The driver compares every pre-settlement choice and post-commit record with a Python transition, then deduplicates the observed snapshots by height. A snapshot retains weights, priorities, pending work, exact IDs, spent jobs, admitted count and creator. Validator indices follow sorted addresses. The single-history widths are 1, 8, 18, 26 and 43. Single-history advancing edge counts are 8, 44, 78 and 96. The driver constructs the Cartesian product of the normalized Go transitions and parses TLC's DOT graph. Exact set comparison covers all 2,914 paired states, 17,300 advancing edges and 1,849 terminal self-loops. TLC counts the initial state as well, giving 19,150 generated states. The two graph digests in `projection.json` use sorted compact JSON arrays and SHA-256. Input labels are checked on the Go side before deduplication. The final comparison uses unlabeled state transitions. The other three TLA+ modules do not participate in this Go parity check.
