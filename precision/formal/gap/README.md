# Shared-budget bound on consecutive proposer slots

Fix one height and a nonempty set D of d designated eligible members whose next turn is of interest. Write m = n − d. The weight of member i is B + xᵢ, with nonnegative integer bonuses totaling at most L. The implementation uses B = 16b and L = 16c. Put M = max over D of xᵢ and let x_D be the sum of bonuses in D. Priorities use a fixed tie order. Each cycle excludes prior winners until everyone has won once. At the next cycle the exclusions clear and priorities carry over.

**Bound.** The number of consecutive slots outside D from an arbitrary starting point is at most

~~~text
m + count(i outside D with x_i > M)
    <= m + min(m, floor((L - x_D) / (1 + M)))
    <= m + min(m, L).
~~~

A gap inside a permutation has at most m slots. Across a cycle boundary, let A be the outside suffix and B the following outside prefix. Each i in their intersection loses to every j in D when j wins in the first cycle, then defeats j while both are eligible in the second. Between these comparisons i and j are each debited once. The change in the pre-debit score difference in favor of i is the number of intervening increments times its weight advantage. With fixed ties the reversal needs a strictly larger weight. Thus i has at least M + 1 bonus units. The union of A and B has at most m members. Counting its size and charging the intersection to the remaining budget gives the bound.

**Sharp examples.** For b = 1, resolution ρ = 16 and m positive, give one unit of work to each of the last g = min(m, ρc) outsiders and none to anyone else. Order D first in ties. Each heavy member gains w = floor(ρc / max(c, g)). Set a = gcd(ρ,w), p = ρ/a − 1 and j = w/a. Choose E at least j + 1. Starting at zero, charge p full failure cycles, then g turns ending in a commit. Charge g turns at each of the next j − 1 heights, with only the last turn succeeding.

At the end of each group, heavy members have identical priorities, as do light members. Each full cycle adds nw to the heavy minus light difference. Charging all heavy members once subtracts nρ. Before group r + 1 for 0 ≤ r < j, the difference is n(pw − rρ) ≥ n(ρ − w) ≥ 0. Thus all heavy members precede the light ones in each partial group. The difference after group j is −nw. In the first full cycle of the next height the light members precede every heavy member. The difference returns to zero. Starting just after the d ready members, the outside suffix of length m is immediately followed by g heavy members of the next cycle. The next winner is in D. For m = 0 the gap is zero.

At n = 16, d = 11 and c = 3 the bound is ten advances. The five heavy bonuses are nine each. Prior charge counts 245, 5, 5, 5, 5, 5, 5, 5, 5 suffice. This is a possible schedule. It gives no frequency or delay estimate.

A slot count becomes a progress statement only under the separate hypotheses of consecutive common round opportunities, a persistently ready set, timely proposal and proof delivery, compatible locks and timely voting. The examples concern one height. A period boundary clears priorities, while an exclusion cycle within the height leaves the computed priorities intact.

## Python enumeration

Run `python -B verify_gap.py` with Python 3.10 or later. It recomputes both the finite search and the constructive schedules, and checks the audit sources against `gap.json`.

| n | B | Maximum total bonus L | Initial zero-sum priorities | Two-cycle schedules | Schedule and nonempty D pairs |
|---:|---|---:|---|---:|---:|
| 4 | 1 and 2 | 4 | every integer vector in [−3, 3]⁴ | 32,340 | 485,100 |
| 7 | 1 | 3 | every integer vector in [−1, 1]⁷ | 47,160 | 5,989,320 |

In this unscaled arithmetic grid, every allowed bonus vector and nonempty D participates. The 6,474,420 pairs cover 43,865,640 first-cycle offsets. The checker represents ready positions by a bit mask, computes the longest internal gap, and examines the outside run across the cycle boundary. That comparison also covers the start of the second cycle if the first outside suffix is empty. It checks each duplicate outsider's strict advantage and the integer packing inequality. Arbitrary small zero-sum priorities broaden the search beyond histories that necessarily occur after settlement. The finite enumeration is a regression check on the proof.

## Go comparison for the sharp examples

Run `python -B verify_gap.py --src TREE` to run the Python enumeration and an isolated Go test. TREE is the prepared period implementation root containing `external/cometbft-v0.39.3`. Use Go 1.26.5 on PATH with dependencies cached. The driver uses `go test -overlay` with the module proxy disabled and writes only temporary files and ordinary build-cache entries. An optional `--record NEWFILE` with `--src TREE` records a fresh output for a separate comparison.

The constructive sweep includes n in {4, 7, 10, 13, 16}, all 1 ≤ d ≤ n and all 1 ≤ c ≤ 64. It covers 2,880 examples with outsiders and 320 all-ready cases. Go receives synthetic post-settlement rows, computes the preceding paths with `Instance.Replay` and independently evaluates each later round from the same predecessor. Python applies one selection and debit at a time. The two computations produce the same SHA-256 over 105,827 ordered selections, including the paths to the target height (3,648 preceding commits). Each LF-terminated row contains n, d, c, phase, step, winner and every post-debit priority as comma-separated base-10 integers. Phase 0 covers the preceding heights and phase 1 covers the target height. Step and winner indices start at zero. The recorded source digests use LF line endings.

The larger Python enumeration and the Go sharp-example comparison cover different scopes. The Go comparison exercises the selection function on supplied weights. Full settlement, consensus votes, clocks and recovery are outside its scope.
