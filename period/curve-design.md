# Additional stock-engine check

We defined this extension at 2026-12-27T08:00:20.360672+00:00 after the three-cell pilot,
during the first instrumented group of trials, and before running the
separate uninstrumented comparison. It does not replace any arm of that
comparison. We wanted matched stock data beyond its 512/s setting.
The additional rows use the existing injector, validators, signature
checks, application, generator and readback without recompilation.
The driver and binaries still have to match the original release.
The only extra file sets the call order. Its SHA-256 digest is
0d0891b97e00b97b279e82d5ba69e9757086b0ed2fc1264c4615ae2e741e9d92.

Two groups use reverse orders of eight 32-second trials. Four rates
(128, 256, 768 and 1,024 requests per second) each have an adjacent
stock and work arm. Each group shares a sorted set of identities and
a signed fixture, using a common prefix within each rate. The order of
the pair flips in the second group. An optional second pair of groups
rotates the sequence by four arms then reverses it. Inclusion depends
on available traffic and time, without a performance stopping rule.
Use all completed groups, retain incomplete captures separately, and
apply the same window estimator and paired percentage as the original
plan. These short curves do not measure the 96-second stability test.
