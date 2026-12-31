"""Docket, Theorem 6 and Supplement S1.2. Python 3.10+, no dependencies.

Run python -B precision/math/theorem6.py from the repository root.
With --json, emit machine-readable counts and the complete worked paths.
Indices inside the calculation start at zero. Reported member IDs start at one.
"""

import argparse
import itertools
import json


def check(ok, *context):
    if not ok:
        raise AssertionError(context)


def relative(n, k, b, c, ell, y):
    """Most charges for K when ell peers together have at most y charges."""
    v = 1 + y // ell
    return k * v + c * (y + (n - ell) * v) // (n * b)


def group_limit(n, k, b, c, ell, d, B):
    """Equation (6), with d missed turns among ell specified outsiders."""
    for z in range(B, -1, -1):
        if z <= relative(n, k, b, c, ell, B - z + d):
            return z
    raise AssertionError("zero must be feasible")


def individual_limit(n, k, b, c, caps, B):
    """Apply the group test for each suffix of the decreasing allowance order."""
    check(len(caps) == n - k and min(caps) >= 0, k, caps)
    sums = itertools.accumulate(sorted(caps))
    # Search the intersection directly. Each individual test is monotone.
    constraints = tuple(enumerate(sums, start=1))
    for z in range(B, -1, -1):
        if all(z <= relative(n, k, b, c, ell, B - z + d)
               for ell, d in constraints):
            return z
    raise AssertionError("empty feasible set")


def ceiling_test(n, k, b, c, ell, d, B, L):
    """S1.2. Strict integer comparison. Caller supplies 0 <= L < B."""
    y = B - L - 1 + d
    v = 1 + y // ell
    return c * (y + (n - ell) * v) < n * b * (L + 1 - k * v)


def witness(n, k, b, c, B, *, caps=None, group=None):
    """Construct one path and check EVERY prefix as it commits.

    Members 0..k-1 form K. Member 0 has the entire bonus. With a group
    allowance, the last ell members form H. All other outsiders fail.
    With separate allowances, sort outsiders by decreasing allowance.
    This simulation updates priority vectors on every charge.
    """
    check((caps is None) != (group is None), "choose one kind of allowance")
    if caps is not None:
        rem = sorted(caps, reverse=True)
        sums = tuple(enumerate(itertools.accumulate(reversed(rem)), start=1))
    else:
        ell, d = group
        left = d
    weights = [b + c] + [b] * (n - 1)
    W = sum(weights)
    priority = [0] * n
    failures = [0] * n
    wins = 0
    path = []
    for h in range(1, B + 1):
        eligible = list(range(n))
        word = []
        while eligible:
            priority = [x + a for x, a in zip(priority, weights)]
            # Python's max retains the first index on a tie.
            winner = max(eligible, key=priority.__getitem__)
            priority[winner] -= W
            word.append(winner + 1)
            if winner < k:
                wins += 1
                break
            if caps is not None:
                if rem[winner - k] == 0:
                    break
                rem[winner - k] -= 1
            elif winner >= n - ell:
                if left == 0:
                    break
                left -= 1
            failures[winner] += 1
            eligible.remove(winner)
        else:
            raise AssertionError("a coalition member always succeeds")
        path.append(word)
        if caps is not None:
            predicted = individual_limit(n, k, b, c, caps, h)
            check(all(x <= y for x, y in zip(failures[k:], sorted(caps, reverse=True))),
                  "allowance", caps, failures)
            # Test inverse design for individual limits, including both sides
            # of the attained boundary. A single strict suffix test suffices.
            for L in (wins - 1, wins):
                if 0 <= L < h:
                    verdict = any(ceiling_test(n, k, b, c, size, budget, h, L)
                                  for size, budget in sums)
                    check(verdict == (wins <= L), "inverse", caps, h, wins, L)
        else:
            predicted = group_limit(n, k, b, c, ell, d, h)
            check(sum(failures[-ell:]) <= d, "group allowance", failures)
        check(sum(priority) == 0 and wins == predicted, n, k, b, c, caps,
              group, h, path, wins, predicted)
    return {"coalition_blocks": wins, "outsider_failures": failures[k:],
            "charges": sum(map(len, path)), "blocks": path}


def exhaustive(b, c):
    """Independent four-member search over assignments and failure paths.

    Compute scores directly as t*a_i - N_i(t-1)*W from charge counts.
    Enumerate success after 0..3 failures at each height, allowing K to
    fail too. No closed form or witness choice prunes this traversal.
    """
    n = 4
    horizon = 5
    ids = range(n)
    groups = [(g, tuple(i for i in ids if i not in g))
              for k in range(1, n) for g in itertools.combinations(ids, k)]
    best = [{} for _ in range(horizon + 1)]
    visits = 0

    def visit(charges, successes, height):
        nonlocal visits
        remaining = list(ids)
        used = list(charges)
        for _ in range(n):
            t = sum(used) + 1
            scores = [t * a - m * W for a, m in zip(weights, used)]
            i = max(remaining, key=lambda j: (scores[j], -j))
            remaining.remove(i)
            used[i] += 1
            # Branch one commits here. The next loop iteration instead
            # treats this selection as a failure at the same height.
            won = successes.copy()
            won[i] += 1
            visits += 1
            misses = [x - y for x, y in zip(used, won)]
            for coalition, peers in groups:
                # All ranks and weight allocations occur. A permutation of
                # the outsider budgets fits iff sorted losses fit sorted caps.
                losses = tuple(sorted(misses[j] for j in peers))
                z = sum(won[j] for j in coalition)
                best[height][losses] = max(best[height].get(losses, -1), z)
            if height < horizon:
                visit(used, won, height + 1)

    vectors = 0
    for bonus in itertools.product(range(c + 1), repeat=n):
        if sum(bonus) <= c:
            weights = [b + x for x in bonus]
            W = sum(weights)
            vectors += 1
            visit([0] * n, [0] * n, 1)
    checks = 0
    for B, table in enumerate(best[1:], start=1):
        for k in (1, 2, 3):
            for caps in itertools.combinations_with_replacement(range(4), n - k):
                found = max(z for losses, z in table.items()
                            if len(losses) == len(caps)
                            and all(x <= y for x, y in zip(losses, caps)))
                predicted = individual_limit(n, k, b, c, caps, B)
                check(found == predicted, b, c, k, caps, B, found, predicted)
                checks += 1
    return dict(b=b, c=c, weight_vectors=vectors, visited=visits, checks=checks)


def design():
    """S7.2. Resolve the 3:1:1:1 allocation for every possible tie rank."""
    rows = []
    for b, c in [(1, 1), (1, 2), (1, 3), (4, 7)]:
        counts = []
        for worker in range(4):
            units = [6 if i == worker else 2 for i in range(4)]
            weights = [16 * b + 16 * c * u // max(c, sum(units)) for u in units]
            won = [0] * 4
            for t in range(1, 21):
                scores = [t * a - m * sum(weights) for a, m in zip(weights, won)]
                won[scores.index(max(scores))] += 1
            counts.append(won[worker])
        limits = [group_limit(4, 1, b, c, 3, d, 20) for d in range(4)]
        rows.append(dict(b=b, c=c, worker_by_rank=counts, maxima_d0_to_d3=limits))
    check([x["worker_by_rank"] for x in rows] == [[i] * 4 for i in (6, 7, 7, 7)], rows)
    check([x["maxima_d0_to_d3"][0] for x in rows] == [8, 10, 11, 10], rows)
    return rows


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--json", action="store_true", help="print detailed paths and counts")
    args = cli.parse_args()
    examples = []
    for c, caps in [(1, [6, 0, 0, 0, 0]), (1, [2, 1, 1, 1, 1]),
                    (3, [10, 0, 0, 0, 0]), (3, [2, 2, 2, 2, 2])]:
        examples.append(dict(c=c, caps=caps, **witness(7, 2, 1, c, 20, caps=caps)))
    check([a["coalition_blocks"] for a in examples] == [8, 11, 12, 15], examples)
    check([a["charges"] for a in examples] == [23, 26, 22, 30], examples)
    param = design()
    grid = [exhaustive(b, c) for b, c in [(1, 1), (1, 3), (2, 2)]]
    check(sum(x["checks"] for x in grid) == 510, grid)
    separate = grouped = thresholds = equalities = 0
    for n in (4, 7, 10, 13, 16):
        for k in range(1, n):
            for b, c in [(1, 1), (1, 2), (1, 3), (4, 7), (16, 48), (1, 64)]:
                if (b, c) != (1, 2):
                    for m in range(21):
                        size = n - k
                        for caps in ([m] * size, [m] + [0] * (size - 1),
                                     [i % (m + 1) for i in range(size)],
                                     [(3*i + 1) % (m + 1) for i in range(size)]):
                            witness(n, k, b, c, 20, caps=caps)
                            separate += 20
                if (b, c) == (1, 64):
                    continue
                for ell in range(1, n - k + 1):
                    for d in (0, 1, 2, 3, 6, 17):
                        witness(n, k, b, c, 23, group=(ell, d))
                        grouped += 23
                        for B in (1, 2, 8, 20, 23):
                            maximum = group_limit(n, k, b, c, ell, d, B)
                            for L in range(B):
                                safe = ceiling_test(n, k, b, c, ell, d, B, L)
                                check(safe == (maximum <= L), n, k, b, c, ell, d, B, L)
                                y = B - L - 1 + d
                                v = 1 + y // ell
                                if c * (y + (n-ell)*v) == n*b*(L + 1 - k*v):
                                    check(not safe and maximum == L + 1, "equality", L)
                                    equalities += 1
                                thresholds += 1
    check((separate, grouped, thresholds) == (378000, 186300, 437400), "coverage")
    check(equalities > 0, "missing boundary cases")
    out = dict(examples=examples, design=param, grid=grid,
               individual_prefixes=separate, group_prefixes=grouped,
               threshold_tests=thresholds, exact_equalities=equalities)
    if args.json:
        print(json.dumps(out, indent=2, sort_keys=True))
    else:
        for x in examples:
            print("n=7 k=2 b=1 c={} B=20 caps={} misses={} maximum={}".format(
                x["c"], x["caps"], sum(x["outsider_failures"]), x["coalition_blocks"]))
        for row in param:
            print("b={} c={} worker by rank={} single-member ceiling (d=0)={}".format(
                row["b"], row["c"], row["worker_by_rank"], row["maxima_d0_to_d3"][0]))
        print("PASS: 510 exhaustive maxima, {} individual and {} group prefixes".format(
              separate, grouped))
        print("PASS: {} integer budget tests including {} strict-boundary equalities".format(
              thresholds, equalities))


if __name__ == "__main__":
    main()
