# Follow-up to an interrupted observation

This is an amendment made **after** the third 16-member trial stopped during evidence collection. The initial plan and records stand. Code under `harness/` and both consensus engines remain frozen.

The observer in the original design read a single WAL path after process termination. Its third 16-member run reported a missing file before requesting any restart. The local log identified the active head. The partial capture cannot tell us the state of the numbered files at that point. A missing head does not establish loss of the recorded vote or success of a restart.

## Separate tests

* Run `python -B wal_rotation.py BUILD/tree` against the same CometBFT autofile package. The first process writes and syncs 11 MB, calls RotateFile and exits. The next checks that the active name is absent, reads the numbered segment, opens the group and compares every byte. This tests a possible mechanism under explicit rotation. It does not reproduce the original timing.
* Keep one local 16-member joint stop at 128/s for 48 s with the revised observer. Subject to the remaining original time and cost limits, take one additional regional observation at the 512/s, 48 s settings of the incomplete joint stop, using a new fixture. No original row is replaced. Retain the diagnostic whether successful or not. The 114 original attempts, the extra omission pairs and any diagnostic have distinct denominators.
* In the diagnostic, after both processes exit, record names, sizes and SHA-256 digests for the entire nonempty WAL file set, even when there is no current head. Refuse unknown names, links and empty sets. The modified observer may extend the stop interval. Do not pool times, requests, lock replay counts or first-quorum coverage with the original experiments. The inventory is metadata, not a copy of the WAL. Reconstruction checks use signed votes, recorded states, subsequent votes and blocks.

## Reproduce

`observer.py` creates a temporary copy of the five controller files, adds the two one-cell schedules to design.py and changes only the post-stop WAL inventory in role.py. Plan hashes identify the derived files. The verifier derives those same two hashes from the checked reference files. All binary hashes and the original checks of cut position, vote, restart, commitments and peer agreement remain in force.

For local execution use `python -B observer.py BUILD/windows-amd64 NEW --label localwal`. For provisioned hosts substitute the Linux binaries, add the same inventory and SSH configuration as in the main guide and choose `--label logcheck`. Use `python -B observer.py NEW BUILD/windows-amd64` for replay on Windows or the Linux binary directory on Linux. With only the result directory the script recounts descriptors. The default verifier calls it on the published observations.
