# Fresh trials

Use these commands only in a disposable test environment. **Offline verification uses none of these services.** A new run produces fresh public keys, claims and timings. The controls stop only the application and consensus processes launched for that run. The harness has no cloud provisioning, billing or release authority. Use a private output location and a nonprivileged account dedicated to testing. Do not publish the generated working directories, private inventory, raw logs or signer files.

## Test a local run

From the repository root, choose a new path outside synchronized folders. Replace `linux-amd64` with `windows-amd64` for a Windows build. Commands here assume `../docket-precision-build` already exists as described in the release guide. The new measurement must use a directory that does not exist yet.

~~~text
python -B precision/harness/measure.py ../docket-precision-build/linux-amd64 ../fresh-local --label local4
python -B precision/verify.py ../fresh-local ../docket-precision-build/linux-amd64 --record ../local-check.json
~~~

For the paired omission check select `--label localquiet`. This label uses a single local pair at 128/s. The regional generator uses `--label quiet` for two pairs. The labels `local4`, `local2` and `local5` are the driver names for four, seven and sixteen logical validators, respectively. Public data directories are named `local4`, `local7` and `local16` to expose committee size. Trial labels and study IDs are both preserved. Use `python -B precision/queues/run.py ../docket-precision-build ../fresh-queues --collect` for the local private-queue adapter. The Go compiler and cached dependencies must be available. `python -B precision/timing.py --src ../docket-precision-build/tree` reruns callback timings. A default call without `--src` recomputes the published medians instead.

## Five-host regional topology

The hardware record is [hardware.json](hardware.json). Use a routed private mesh. The supplied harness checks for four distinct Linux validator machines and a fifth machine for measurement. The reference setup is four vCPUs per host. The published regional verification expects this configuration. On the load machine use Python 3.11 or newer with cryptography and the OpenSSH client. On each validator host use Python 3.11 or newer, an SSH server and a writable temporary filesystem permitting the Linux binaries. Synchronize host clocks and keep the measurement client and its controller on the same load host.

1. Create a private JSON inventory outside this repository. It contains a single `roles` object. The five keys are `v1`, `v2`, `v3`, `v4` and `loadgen`. Each value has exactly the fields `region`, `ip` and `ssh`. Use region labels `beijing`, `beijing`, `shanghai`, `shenzhen` and `beijing` in that order. Supply distinct assigned RFC 1918 addresses and distinct short SSH aliases. No address from the recorded deployment is required.
2. From the generator, verify host keys in a dedicated SSH configuration and use noninteractive authentication. Permit the generator to reach only the validator SSH service. The driver requires strict host-key checking and disables agent forwarding. On physical validator index `j`, allow direct TCP forwarding only to its own loopback RPC addresses `127.0.2.(21+i)` on port 26657, where logical index `i` is between 0 and 15 inclusive and `i mod 4 = j`. These forwards are used for timed submissions and observation as well as for control reads. Neither RPC nor ABCI needs public exposure.
3. Allow peer communication among the validator hosts on their private addresses, TCP ports 26656 through 26659 for up to four processes per host. The first four logical processes each use the first port, one per machine. Additional processes use the next port on the same host. Use a dedicated controller with available loopback addresses and no existing listeners on the corresponding RPC ports. The driver checks each fresh full mesh.
4. Build with the pinned sources. Place `bin/` from the build alongside the checked-out harness on the generator or provide an absolute bin path. Runs import the five harness files unchanged. The controller distributes the verified Linux binaries and creates temporary working directories with new node and signing identities. Launch one study at a time. Preserve the first capture even if a test fails.

The following examples use symbolic private file names and a Linux shell. Replace paths with the controlled deployment paths. Do not change the measured binaries to select a schedule.

~~~text
python3 -B -u precision/harness/measure.py BUILD/bin RESULTS/pilot --inventory PRIVATE/inventory.json --cfg PRIVATE/client.conf --label pilot
python3 -B -u precision/harness/measure.py BUILD/bin RESULTS/quiet --inventory PRIVATE/inventory.json --cfg PRIVATE/client.conf --label quiet
python3 -B -u precision/harness/measure.py BUILD/bin RESULTS/loaded --inventory PRIVATE/inventory.json --cfg PRIVATE/client.conf --label loaded
python3 -B -u precision/curve.py BUILD/bin RESULTS/curve --inventory PRIVATE/inventory.json --cfg PRIVATE/client.conf --label curve
~~~

[design.py](harness/design.py) defines the standard suite labels, replica assignments and order. [curve.py](curve.py) adds the optional rate order. For a standard suite repeat its plan.json label and invoke verify.py with a new --record destination for its outputs. Use the [WAL diagnostic guide](diagnostic.md) for its separate observer and verification commands. The input digest is checked before peer measurements. A mismatched executable, absent response file or failed completion check is grounds to retain the trace for diagnosis. Shut down the temporary deployment after retrieving and verifying results.

No local queue adapter is used on the remote hosts. For simultaneous stops at higher logical counts, groups share hardware and can experience correlated local processing delays. The controller stays up throughout the prescribed process stops. Its administrative channel is distinct from the measurement connections.


## Sequence, measurements and evidence

The frozen harness checks active settings for consensus timeouts. Propose starts at 3 seconds. Prevote and precommit each start at 1 second. All three increase by 500 ms per native round. Commit waits 100 ms and the skip option is disabled. [Warm TCP echoes](rtt.json) use one clock per client direction before workloads. Use `python -B precision/verify_rtt.py` from the root to verify and summarize the stored samples. We make no claim about an upper delay bound.

Campaign order is pilot, quiet, large, medium, loaded, compare, curve, steady, skew, overload. The plan permits two additional pairs at 512/s under `quiet512` if both headroom and time allow. The manifest and [trial counts](tables/totals.csv) identify the campaigns that actually ran. Only a completed network with validated records contributes to a performance estimate. Keep unsuccessful observations too. Do not count control-plane connections as nodes or process interruptions.

The [local pressure check](pressure-plan.md) uses its own order wrapper. It is separate from the regional curve. This distinction also applies to the local private-queue adapter and Windows calibration trials. The first local queue sequence stopped during trial ten. All nine complete records and the outstanding start are retained separately in `queue-interruption/`. The restarted design contains eight whole groups and none of the original attempt.
