# Docket. Four validators on one Windows host (Section S13)

Use Python 3.11+ with the cryptography package. Extract to a new directory. From there run

~~~text
python -B replay.py
~~~

The local Python check uses signed synthetic claims, block records, application states and proposal suppression logs. It recomputes both settlements, checks each proposer against a second scheduler and compares the read intervals with the supplied observations. No network access or private keys are needed. This mode does not verify native vote signatures.

To include native block and vote checks build the verifier from the base release at [the pinned revision](https://github.com/ermalimust/Docket-Verification/tree/6b92b7c1dce1039505ffa92292ab0c584f48759d/precision). Follow precision/README.md there for the prerequisites (Go 1.26.5 and Git). In that checkout run

~~~text
python -B precision/rebuild.py ../docket-precision-build
~~~

Return to this directory. Supply the folder containing audit or audit.exe. For example on Windows

~~~text
python -B replay.py ../docket-precision-build/windows-amd64
~~~

On Linux use the linux-amd64 subdirectory. The detailed expected counts are in expected/four.json and expected/sparse.json. The four runs used 455 commits in total. These are independent local checks. They are separate from the 114 regional attempts. Times for the single trials describe the recorded runs only.

### Additional check for Section S12

From this directory pass the path to the public precision/crash directory as the argument to tails.py. It groups missed deadlines by block and reports the ingress gap and each validator's initial choice at the observed retry. Indices in this check are zero-based. See expected/tail.json.

### Fresh loopback trials

The public precision/ scripts included here are byte-identical to those in the base release. The extra drivers change only the intervention plan or the read horizon. To rerun on an isolated Windows host with a fresh output directory outside OneDrive

~~~text
python -B silent4.py ../docket-precision-build/windows-amd64 new-silence
python -B sparse4.py ../docket-precision-build/windows-amd64 new-sparse
python -B check4.py new-silence ../docket-precision-build/windows-amd64
python -B checksparse.py new-sparse ../docket-precision-build/windows-amd64
~~~

These commands create ephemeral validator processes and fresh keys on loopback. Run the two tests sequentially. The recorded silences cover every round in which the first address could be chosen at heights 21 through 40. The sparse test makes a temporary copy of the reader to extend its inspection to height 41. Timing and the number of transactions at settlement can vary. Original observations are kept in local4/ and sparse/. A new run with other missed turns may fail the exact sequence check.
