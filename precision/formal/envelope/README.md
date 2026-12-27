# Native proposal completion checks

These unit tests exercise the period implementation's Go envelope checks. They complement the abstract creation-round model. Each case uses a synthetic height, fresh in-memory test keys, an independent native vote set and synthetic block bytes. No peer or running validator participates.

## Replay

Use Python 3.10 or later. From this directory the first command checks the recorded counts and audit file hashes. The second reruns the native test with Go 1.26.5 on PATH and its dependencies already cached. Replace TREE with the root of the prepared period implementation containing `external/cometbft-v0.39.3`.

~~~text
python -B verify_envelope.py
python -B verify_envelope.py --src TREE
~~~

The driver runs an isolated `go test -overlay` with the module proxy disabled. It creates files in temporary storage and allows the normal Go build cache. The implementation remains unchanged. An optional `--record NEWFILE` on a full run writes a separate record for comparison. The LF-normalized SHA-256 entries cover the test, driver, five selected implementation files and two methods of `consensus/state.go`. A separate build manifest is needed to identify the full executable.

## Test matrix

There are 4, 7 or 16 equal voters. The first proposer weight is 64 and all other weights are 16. Starting at zero priority, each complete exclusion cycle raises the first member's lead while the others remain tied and keep address order. This gives an independent expected order for `Replay`. Current rounds include 0 through n + 1, 128 and 129. Distinct candidate creation rounds are selected from 0, r − 1, r and r + 1, omitting negatives. Valid proof-round indices are selected from 0, r − 1 and the candidate creation round, restricted to [0, r).

Each designated test proposer signs the outer proposal. The code calls `State.defaultSetProposal`, checks the author using `Instance.Author` and compares `State.docketEnvelope` and `State.isProposalComplete` against the expected result for accepted outer envelopes. In the relay cases `HeightVoteSet.AddVote` verifies signed prevotes and the test checks the resulting native two-thirds majority before asking whether the proposal is complete. Each case uses a new state.

| Observation | Cases |
|---|---:|
| Fresh, matching author and creation round | 39 |
| Relay, matching earlier exact-ID quorum at or after creation | 102 |
| Wrong fresh round, same designated owner | 5 |
| Wrong fresh round, different designated owner | 103 |
| Creation round later than the supplied proof round | 171 |
| One vote short of quorum | 273 |
| Quorum for nil | 273 |
| Quorum for a different block | 273 |
| Quorum with the same block hash and different part-set header | 273 |
| Invalid proof-round index | 78 |
| Unexpected proposal signer | 39 |
| Unexpected block author | 39 |
| Supplied block parts disagree with the signed proposal | 39 |
| **Total** | **1,707** |

Only the first two rows are expected to complete. Invalid proof indices and wrong signers are rejected at the outer signature and range gate. The fixture supplies votes independently to test a local predicate. It does not generate entire histories for every vote set. The check excludes block execution, ABCI validity, synchronization, locked-voter behavior, wall-clock time and consensus liveness. In particular, testing rounds 128 and 129 at this interface does not establish that a deployed network reaches them.
