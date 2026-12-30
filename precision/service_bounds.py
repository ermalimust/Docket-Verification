"""Integer service bounds for Docket. Python 3.11+, standard library.

Run python -B precision/service_bounds.py from the repository root.
Member indices in returned paths start at 1. Paths end at the first charge
that creates the committed block. Relays add no charges. All checks below
are on the scheduling model, independent of the network observations.
"""
import json
from collections import Counter
from itertools import combinations, product
from math import comb


def require(ok, what):
    if not ok:
        raise ValueError(what)


def relative(n, b, c, k, ell, d):
    """R_{k,ell}(d) bounds N_K while the disjoint H has N_H <= d."""
    require(0 < k <= n - ell and 0 < ell < n and d >= 0, "groups or count")
    require(b > 0 and c >= 0, "baseline or budget")
    # c=0 here denotes the equal-weight comparison.
    u = 1 + d // ell
    return k * u + c * (d + (n - ell) * u) // (n * b)


def maximum(n, b, c, k, ell, blocks, d):
    """Last feasible z when F_H <= d. The right side decreases weakly in z."""
    require(blocks >= 0 and d >= 0, "prefix or failure budget")
    lo, hi = 0, blocks
    while lo < hi:
        z = (lo + hi + 1) // 2
        if z <= relative(n, b, c, k, ell, blocks - z + d):
            lo = z
        else:
            hi = z - 1
    return lo


def silent(n, b, c, k, blocks):
    """Upper bound if every charge outside K yields its creator's block."""
    require(blocks > 0, "nonempty prefix")
    return min(k * blocks, relative(n, b, c, k, n - k, blocks - 1))


def path(weights, blocks, success):
    """Direct priority recurrence with temporary exclusions and fixed ties."""
    n, w = len(weights), sum(weights)
    priority = [0] * n
    charged = 0
    words = []
    for _ in range(blocks):
        word, active = [], list(range(n))
        while True:
            if not active:
                active = list(range(n))
            for i, a in enumerate(weights):
                priority[i] += a
            winner = max(active, key=priority.__getitem__)
            priority[winner] -= w
            word.append(winner + 1)
            charged += 1
            if success(winner + 1, charged):
                break
            active.remove(winner)
            require(charged <= blocks * n * 4, "unbounded test path")
        words.append(word)
    return words


def extremal(n, b, c, k, ell, d, length):
    """First k always succeed. Last ell fail on their first d combined charges.
    The intervening members always fail. All bonus units go to member 1.
    """
    left = d

    def success(member, _):
        nonlocal left
        if member <= k:
            return True
        if member <= n - ell:
            return False
        if left:
            left -= 1
            return False
        return True

    return path([b + c] + [b] * (n - 1), length, success)


def small_grid():
    """All n=4 ordered weight vectors with total integer bonus <= c.

    The second selector uses the count identity rather than the priority
    recurrence in path(). At each height it tries creation rounds 0..4,
    including the start of a second exclusion cycle. It checks every disjoint
    nonempty K,H. This finite grid includes equal weights and exact witnesses.
    """
    n = 4
    group = {m: tuple(combinations(range(n), m)) for m in range(1, n)}
    disjoint = [
        (k, ell, a, b) for k in group for ell in group
        for a in group[k] for b in group[ell] if set(a).isdisjoint(b)
    ]
    groups = sorted({(k, ell) for k, ell, _, _ in disjoint})
    cases = Counter()
    for c in (1, 2, 3):
        peaks = {}
        for bonus in product(range(c + 1), repeat=n):
            if sum(bonus) > c:
                continue
            cases["weight_budget_pairs"] += 1
            weights = [1 + a for a in bonus]
            w = sum(weights)
            starts = {((0,) * n, (0,) * n)}
            for height in range(1, 5):
                ends = set()
                for old, made in starts:
                    count, active = list(old), set(range(n))
                    for _ in range(5):
                        if not active:
                            active.update(range(n))
                        t = sum(count) + 1
                        winner = min(active, key=lambda j: (w * count[j] - t * weights[j], j))
                        active.remove(winner)
                        count[winner] += 1
                        created = list(made)
                        created[winner] += 1
                        ends.add((tuple(count), tuple(created)))
                cases["height_end_states"] += len(ends)
                for count, made in ends:
                    for k, ell, a, h in disjoint:
                        nk = sum(count[i] for i in a)
                        nh = sum(count[i] for i in h)
                        bk = sum(made[i] for i in a)
                        fh = nh - sum(made[i] for i in h)
                        require(nk <= relative(n, 1, c, k, ell, nh), "integer bound")
                        require(nk <= relative(n, 1, c, k, ell, height - bk + fh), "block bound")
                        if k + ell == n and fh == 0:
                            require(nk - bk <= silent(n, 1, c, k, height), "silence")
                        key = (k, ell, height, fh)
                        peaks[key] = max(peaks.get(key, -1), bk)
                        cases["disjoint_group_checks"] += 1
                starts = ends
        for (k, ell), height in product(groups, range(1, 5)):
            best = -1
            for d in range(5):
                best = max(best, peaks.get((k, ell, height, d), -1))
                require(best == maximum(n, 1, c, k, ell, height, d), "grid maximum")
                cases["grid_maxima"] += 1
    require(cases["weight_budget_pairs"] == sum(comb(c + n, n) for c in (1, 2, 3)),
            "weight grid")
    require(cases["height_end_states"] == 17189 and cases["disjoint_group_checks"] == 859450,
            "incomplete state or group check")
    require(cases["grid_maxima"] == 360, "incomplete maximum check")
    return dict(cases)


def witness_grid():
    """Compare actual block creators against the integer maximum for all prefixes."""
    counts = Counter()
    for n, b, c in product((4, 7, 10, 13, 16), (1, 2, 3), (1, 2, 3, 4, 7, 64)):
        for ell in range(1, n):
            for k, d in product(range(1, n - ell + 1), (0, 1, 2, 5, 12, 19)):
                length = 20
                if k + ell == n:
                    # Force the first successful H block into the tested window.
                    deadline = relative(n, b, c, k, ell, d) + 1
                    length = max(length, deadline)
                words = extremal(n, b, c, k, ell, d, length)
                bk = 0
                for height, word in enumerate(words, 1):
                    bk += int(word[-1] <= k)
                    if height <= 20:
                        require(bk == maximum(n, b, c, k, ell, height, d), "attainment")
                        counts["attained_prefix_maxima"] += 1
                if k + ell == n:
                    first_h = next(i for i, word in enumerate(words, 1) if word[-1] > k)
                    require(first_h == deadline, "inclusion deadline")
                    counts["attained_inclusion_thresholds"] += 1
    require(counts["attained_prefix_maxima"] == 583200 and
            counts["attained_inclusion_thresholds"] == 4860, "construction grid")
    return dict(counts)


def examples():
    omissions = {}
    for c, expected in ((0, 8), (2, 15), (3, 19)):
        words = path([1 + c] + [1] * 6, 20, lambda i, _: i > 2)
        failures = sum(len(word) - 1 for word in words)
        require(silent(7, 1, c, 2, 20) == failures == expected, "seven-member silence")
        omissions[str(c)] = dict(failures=failures, words=words)
    # One proof for all d=5v+r: R(d)=4v+R(r), and 5R(r)-4r <= 10.
    residues = [relative(7, 1, 2, 2, 5, r) for r in range(5)]
    require(residues == [2, 2, 3, 3, 3] and max(5 * v - 4 * r for r, v in enumerate(residues)) == 10,
            "budget-two residues")
    maxima = {}
    for e in (20, 200):
        charges = path([3, 1, 1, 1, 1, 1, 1], e, lambda *_: True)
        cycle = [1, 2, 3, 4, 1, 5, 6, 7, 1]
        require([w[-1] for w in charges] == (cycle * (e // 9 + 1))[:e], "budget-two cycle")
        count = sum(word[-1] <= 2 for word in charges)
        require(9 * count == 4 * e + 10, "budget-two full period")
        maxima[str(e)] = count
    words = extremal(7, 1, 3, 2, 3, 0, 20)
    require(sum(word[-1] <= 2 for word in words) == maximum(7, 1, 3, 2, 3, 20, 0) == 13,
            "two of seven, three successful outsiders")
    require(relative(7, 1, 3, 2, 3, 6) == 13, "14 blocks ruled out")
    take = extremal(7, 1, 3, 2, 5, 2, 4)
    require(take == [[1], [2], [3, 1], [4, 5]], "inclusion path")
    require(relative(7, 1, 3, 2, 5, 2) + 1 == 4, "fourth block")
    # Exact for multiples of five blocks with these budgets. A general
    # upper bound for other parameters need not be attained.
    for c in (0, 2, 3):
        extended = path([1 + c] + [1] * 6, 4095, lambda i, _: i > 2)
        total = 0
        for height, word in enumerate(extended, 1):
            total += len(word) - 1
            if c == 3 and height == 25:
                shifted = sum(len(w) - 1 for w in extended[5:25])
                require(shifted == 20, "shifted window, not a period prefix")
            if height % 5 == 0:
                require(silent(7, 1, c, 2, height) == total, "five-block increments")
    return dict(silence=omissions, max_pair_charges_c2=maxima,
                block_maximum_13_of_20=words, inclusion_at_4=take)


def report():
    return dict(examples=examples(), exhaustive=small_grid(), constructions=witness_grid())


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
