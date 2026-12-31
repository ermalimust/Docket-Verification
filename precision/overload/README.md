# A matched three-region load staircase

In a fresh allocation, four voting replicas ran on four machines in Beijing (two), Shanghai and Shenzhen. A fifth machine in Beijing sent requests and read blocks from one ingress. Each machine had four vCPUs and 8 GiB RAM. The original 114 attempts, the later 16 pairs and the private-queue and silent-proposer trials are separate studies.

## Read the evidence

From the repository root, with Python 3.11 or later, run

```text
python -B precision/overload/report.py
python -B precision/overload/test_design.py
python -B precision/overload/echo_rtt.py
```

The first command reconstructs the three-policy comparisons in Supplement Table S16. It cross-checks the stored run metrics against the original per-request responses and first block reads. It also checks the manifest, group order, stopped escalation and files in `results/`. The second exercises dispatch and planned clocks, missing requests, order rotation and the strict cutoff. The third summarizes the 384 TCP echoes recorded before the first trial.

For all signed inputs and state transitions, install `cryptography` as for the parent artifact, then run

```text
python -B precision/overload/check.py
```

To validate native block IDs, part sets and commit signatures too, supply `--bin PATH/linux-amd64` or `--bin PATH/windows-amd64` using the platform build under PATH from `../REPRODUCE.md`. Only use your local trusted build. The executable digest is checked. Add `--workers 2` to replay two groups concurrently if memory permits. The default compares results in place. To write a separate copy, add `--write NEW_DIRECTORY`. The signed-fixture replay takes longer than the timing check. The native summary is regenerated only with `--bin`.

## Design and analysis

`protocol.json` pins the six candidate offers, order, programs and escalation rule before dispatch. At each offer three fresh matched groups used the same four validators, genesis, signed 727-byte claims and nominal schedule within each group. The first subject receives half the jobs in every full six. All policies occur once per position at each offer. Order follows a cyclic design with the direction reversed on alternate levels. No failures were injected. Each network has a fresh state. Runs within a triple are sequential and share an allocation.

* P (Stock) uses native CometBFT and processes the same bytes as opaque transactions. R (RR) and W (Work) both check claims on the modified engine. RR rotates with equal weights. Work uses 20-height periods, baseline 1, shared bonus 3 and resolution 16.
* The 32 client lanes issue each transaction at most once. Each lane waits for the previous call before its next dispatch. A scheduled request may therefore leave late or remain unsent. A positive acknowledgment is distinct from observing its containing block. All timestamps used to compute delay come from the client, in microseconds. The ingress is polled in height order until all scheduled requests are read or follow-up ends, at most 25 s after injection.
* A run crosses when fewer than 95% of **all scheduled** requests are read by injection close and fewer than 95% are read within two seconds of dispatch, including follow-up for that deadline. Equality at 95% does not cross. An arm crosses a level in at least two of three runs. Escalation ends when all arms cross at one level, the preset ladder ends or the budget gate closes. This joint stress indicator differs from the four limits in S4.3. Those limits are evaluated separately for 96-second runs only. Shorter stress windows compare policies within an offer. These are finite observations of sender, ingress, application and consensus together.
* `results/runs.csv` lists all scheduled outcomes per network. `seen_in` counts reads by injection close, `post2` reads by dispatch plus two seconds and `by_2s` reads by planned time plus two seconds. `observed` includes follow-up. Quantiles use the ceil rank among observed requests. RPC or transport errors and nonzero application codes are separate. `results/details.json` includes interval bins and 96-second criteria. `results/paired.csv` subtracts values within a matched group. The unit of repetition is a fresh network, not a request.
* `results/summary.json` pools counts and shows the minimum, median and maximum across three runs. Table S16 reports pooled percentages with identical denominators per arm at a given offer. Its last column counts individual runs crossing both thresholds before pooling. `results/native.json` lists native checks for each group in ascending offer, then group order.

## Original records and code

Under `records/loadRATE` the plan and start/finish ledgers identify each network by group, position and arm. `input-G.json.gz` retains the public genesis, policy, recipients, each original signature and a digest of the entire signed input. Deterministic job fields are expanded before signature verification. Run files preserve dispatch, acknowledgment, read and block evidence. No node credentials, account identifiers, host addresses or management logs are included. `rtt.json` gives measurements between role numbers.

The procedure reuses the existing applications and both engines. `python -B precision/overload/build.py PATH OUT linux` (or `windows`) builds a sender with two larger input limits and copies the five pinned executables to a new directory. The fresh sender is compared with the frozen binary hash. See `../deployment.md` for isolated hosts. The driver accepts e.g. `python -B precision/overload/harness/measure.py OUT NEW_RESULTS --label load1024` for a loopback run. Fresh measurements draw new disposable keys. No cloud login or live workload is needed to reproduce the published tables.
