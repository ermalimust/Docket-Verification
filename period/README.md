# Docket with period settlement and native-round recovery

This directory contains the period implementation, its signed synthetic evidence, the finite models and the measurements used in the revised manuscript. The [historical regional campaign](../regional/README.md) used cumulative credits and separate timeout certificates. The two releases have different protocols. Do not pool their trials.

**Start with the results.** [Grouped estimates](aggregates.json) contain group sizes, counts, matched effects, replay denominators and the finite-window criteria. Use [the table guide](measurements.md) to read the fields.

[Trial counts](tables/totals.csv), [trial-level observations](tables/attempts.csv), [matched pairs](tables/pairs.csv), [target votes](tables/turns.csv), [restarted members](tables/rejoins.csv), [request cohorts](tables/phases.csv), [within-run windows](tables/windows.csv), [settlement periods](tables/periods.csv), [follow-up cutoffs](tables/followup.csv), [private queues](tables/queues.csv), [earlier timing pairs](tables/previous.csv) and [two earlier local batches](earlier/tails.csv) are plain CSV files. Each row in the observation tables identifies its original trial by suite and index. Omitted controls or incomplete captures never count as successful trials. See [the capture guide](measurements.md) for the denominators.

The [frozen execution manifest](release.json) covers the measured drivers and binaries. The [analysis decisions](analysis-plan.md) preceded the first regional trial. The [extra comparison](curve-design.md) was specified separately after the pilot. The [patch](period.patch) is against the pinned predecessor source obtained by the rebuild command below. No production credentials, executable validator binaries or private network inventories are required to check the records.

## Recount without a cloud account

Use Python 3.11 or later from the root of a complete checkout. Keep file bytes and line endings unchanged. Use ordinary mode without `-O`. The standard library is enough for the first command.

~~~text
python -B period/verify_all.py
~~~

This checks the file manifest, independently recounts the finite service cases, checks the stored model outputs, recomputes callback summaries and rebuilds the published CSVs from the stored records. Some of the CSVs also use the checked summaries in `results/`. This command skips native signature verification, recompilation and TLC. To save another set of CSVs in a new empty location run `python -B period/recount.py --output ../new-tables` with a path that does not yet exist.

## Rebuild and verify the signed records

Use x86-64 Linux or Windows, Git, the Go 1.26.5 toolchain on PATH, and the pinned Python dependency in the root `requirements.txt`. We used Python 3.12.14 and cryptography 50.0.2 for analysis. The build uses the Go module cache and may need access to public Go dependencies the first time. The implementation is reconstructed from the archived release and the patch. Use a short new directory outside the repository and outside any sync folder. Logical paths such as `../docket-period-build` below can be replaced with absolute paths.

~~~text
python -m pip install -r requirements.txt
python -B period/rebuild.py ../docket-period-build
python -B period/verify_all.py --build ../docket-period-build
~~~

The build compares the Linux and Windows hashes before accepting the output. The executable directory used on the five hosts is `bin/` under the new build. The independently compiled `blocks` and `audit` programs run locally during verification. The script checks the signed task fixtures and reconstructs ordered admissions, block bytes, part sets, native commits, proposed post-state markers, proposer choices and cut records. It then repeats the local queue, key-switch and storage checks. The [height 1190 test](durability.py) runs a temporary Go test overlay on the rebuilt application. Over 1,210 synthetic commits it checks the reopening of both indexes six times, one tentative successor replayed to the same bytes and four refusals to open inconsistent histories. It also checks the settlement at height 1200. This test does not start a validator network. Allow working space for the checkout, module and build caches and transient decompressed blocks. An individual campaign can be checked with `--build ../docket-period-build --campaigns-only --only pilot`. See [local checks](math/readme.md) for a separate comparison using Go function bodies.

## Rerun the bounded models

Use Java 17 and the [official TLA+ tools 1.8.0](https://github.com/tlaplus/tlaplus/releases/tag/v1.8.0). The driver checks the supplied JAR hash. It does not download software. Replace `JAR` with the absolute path to that file.

~~~text
python -B period/verify_all.py --models-only --build ../docket-period-build --jar JAR
~~~

[Model boundaries](formal/public/README.md), [ready-set gap](formal/gap/README.md), [propagation check](formal/availability/verify_propagation.py) and [native envelope checks](formal/envelope/README.md) describe the abstraction and the deliberately changed controls. A negative control in TLC is a counterexample to a modified rule or property. It is not an observed deployment failure. The Go projection comparison supplies a predecessor and checks a finite graph. It does not verify every instruction, network interleaving or crash point of the integrated engine.

See [deployment and new measurements](deployment.md) only to run new experiments. There is no need to rent machines to reproduce the archived results.


## Interpretation and plots

The four-validator study `compare` uses a 32-second injection window
without detailed per-vote tracing. `loaded` uses the same offered rate
with message gates and vote tracing. Its six unique conditions include
two matched hold controls without exits and an unperturbed baseline. The additional seven- and sixteen-validator
process groups share four physical validator hosts. Only the separate
96-second trials enter the finite stability test. Consult the
[deployment notes](deployment.md) for the management interruption and
the [additional local pressure plan](pressure-plan.md) for the longer
range of local offered rates.

Use `python -B period/figures.py NEW_DIRECTORY` from the root to produce
the empirical plots after verification. This optional step requires
Matplotlib and NumPy. The plotting program reads the stored tables and
uses a new destination for editable SVG, vector PDF and raster previews.
The article's motivating diagram is part of the manuscript source.

