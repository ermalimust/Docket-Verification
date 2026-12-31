# Period settlement and charged service

## Theorem 6

Run from the repository root with Python 3.10+ and the standard library.
The script is independent of all other files and writes only to stdout.
A failed check exits with a nonzero status, including in optimized Python.

~~~console
python -B precision/math/theorem6.py
python -B precision/math/theorem6.py --json
~~~

Compare the parsed JSON with [theorem6.json](theorem6.json).
The file records one-based member IDs. Each inner list in `blocks` is a
height in order from the period reset. Its last member creates the block.
The preceding entries are failed charges. A later relay adds no charge.
The script recomputes all results without reading the expected JSON.

### Reading the examples

With seven members, K consists of the first two members in tie order.
Members 3 through 7 have individual integer limits on missed turns.
The first coalition member gets the entire bonus. The others receive
the baseline. Coalition members succeed on every charge. Outsiders
are ordered by decreasing allowance, each failing until it has spent
its own allowance and succeeding thereafter.

| b | c | Outsider allowances in tie order | Misses used | Charges | Coalition blocks of 20 |
|---|---|---|---:|---:|---:|
|1|1|6,0,0,0,0|3|23|8|
|1|1|2,1,1,1,1|6|26|11|
|1|3|10,0,0,0,0|2|22|12|
|1|3|2,2,2,2,2|10|30|15|

The limits describe feasible scheduling paths from reset. They hold for
any fixed tie order. Attainment ranges over tie positions and assumes a
full award and the stated failures are possible. Equal totals of the
allowances can correspond to different numbers of actual missed turns.

### Formulas and checks

* For a coalition of size `k`, let `ell` be the size of a specified
  disjoint group and `d` its allowed number of failed charges. For `B`
  commits, try coalition counts `z` from B down to zero. Put
  `y = B - z + d`, `v = 1 + floor(y / ell)` and `m = n - ell`.
  The test is `z <= k*v + floor(c*(y + m*v)/(n*b))`. The largest
  feasible z gives Eq. (6). With individual limits require this test
  for every ell, setting d to the sum of the ell smallest allowances.
* S1.2 tests a ceiling `0 <= L < B` by excluding `z = L+1`.
  At that z require `c*(y+m*v) < n*b*(L+1-k*v)`. Equality allows
  L+1. With individual limits, excluding L+1 for any one ell suffices.
* In S7.2 the six two-unit jobs credit one worker with six units and
  each peer with two. The script checks the four possible worker ranks
  at resolution 16. For b=1 and successful peers the ceiling of ten out
  of twenty requires `13*c < 28`. With c=2 the worker gets seven and
  any single member can get at most ten even with invented work. The
  c=2 calculation is analytical. The regional trials used c=3.
* The independent search enumerates all nonempty proper coalitions and
  integer bonus allocations of total at most c for n=4, (b,c) in
  {(1,1),(1,3),(2,2)}, one through five commits and zero through
  three failures at each height. Each outsider has an allowance from
  zero to three. It scores eligibility directly from past counts,
  without using the witness, and checks 510 maxima. Other checks
  update the priority vector on each turn.
* The construction grids cover n=4,7,10,13,16 and every coalition
  size 1 through n-1. They check 378,000 individual-limit prefixes,
  186,300 group-limit prefixes and 437,400 integer ceiling tests
  (103 exact equalities). Counts include repeated inputs. The
  finite grids supplement the general proof in the manuscript.

## Other period checks


These tests check the arithmetic of the work-based scheduler. Both use
integer comparisons. No credentials, upstream network or live replicas
are needed. Use Python 3.12 and Go 1.26.5.

## Model

Run the following in this directory.

~~~text
python -B period_check.py --verify period_results.json
~~~

The Python model credits only the previous period and divides one
bonus budget among all members. Each height begins with all members
eligible. A creation in round r costs r+1 choices. Every n choices
within a height restore full eligibility. The model checks the
winner against each eligible peer, aggregate charges and the
successful-block bound at all prefixes of the specified short paths.
The three-member grid is an arithmetic example outside the
implementation's membership range. The four-member grid includes
all 256 work vectors in {0, 1, 2, 3}^4. With b = 1, c = 3 and
resolution 16 these produce 240 distinct settled vectors. The baseline
is 16 and the total bonus is at most 48. The first positive bonus
requires at least 1/48 of admitted credits when their sum exceeds three.
If the sum is at most three each whole unit instead adds 16. A positive
bonus need not add a turn in a short period.

Across both grids, the checker tests the silent-member bound only at
committed prefixes where every failed turn belongs to the tested set.
The 598,319 eligible instances include sets that also win some blocks.
Run python -B chairman_example.py for the small exclusion example.
Where all weights share a factor the normalized recurrence is identical.

Additional checks include one failed choice in a two-hundred-block
period, the earliest guaranteed turn, the deadline for a request that
a successful author can include and the effect of rounding. The
saved JSON reports repetitions of finite input grids. It does not
represent independent network runs.

## Arithmetic comparison with Go

First reconstruct the source using the parent project's build
instructions. In the command below, replace SRC by a relative or
absolute path to the reconstructed root containing both
code/cometbft_integration and external/cometbft-v0.39.3.

~~~text
python -B go_period_parity.py SRC --verify go_period_results.json
~~~

Use --go to specify the Go executable if it is outside PATH.
Use --work to choose an existing parent for the disposable build.
The script checks the digests of the source excerpts after normalizing
line endings. It compiles the complete scheduler rules file, the
application's unchanged state types and its settle, projection and
finish functions in a temporary module with a separate cache.
It supplies synthetic numeric inputs to the work profile, compares
the selected member, weights, priorities and work counters with a
second Python implementation, and checks that replay leaves its input
unchanged. It also checks that a selected author survives a round trip
through the packet decoder.

Ordinary rounds are recomputed one choice at a time. For very large
rounds, the Python oracle starts from the count of completed cycles
and compares the absolute index times each weight less its accumulated
debits. Some tests deliberately exercise arithmetic states outside
the sampled ledger histories, including negative or out-of-range inputs.
The JSON separates expected rejections. The deterministic input and
output streams are hashed in batches of at most 1,024 cases.

These checks do not inspect the consensus lock, establish end-to-end
liveness, or prove that every implementation trace refines the model.
Both scripts print a fresh JSON report if --verify is omitted.

## Exact bound with two beneficiaries in a seven-member committee

Run `python -B finite_share.py` here to check the attaining family
for all 409 multiples of ten supported by the implementation. With
unit baseline and three bonus units the first two members win 12
of 22 charges for E = 20 and 102 of 202 for E = 200. Failed charges
3 and 5 are the first choices at committed positions 3 and 4.
The separate Go parity program tests both paths from settlement
through every creation and end-of-height callback. The upper bound
uses integer counts and the lower guarantee for each outsider.
These examples are deterministic calculations, not network trials.

## Persistent omissions

Run python -B silent_patterns.py to check the transient and repeating height paths, priority changes per cycle and exposure counts in the four- and seven-member examples. These are predictions for timely outsiders. The separate measurement traces identify actual paths and delays.
