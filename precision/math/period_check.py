"""Exact, offline checks of the period-settled scheduling model.

Python 3.11+, standard library only. Run "python -B period_check.py", or
"python -B period_check.py --verify period_results.json" to check the frozen report.
The search covers finite grids. It neither proves the theorems nor runs a ledger.
Member numbers in the example reports are one-based. Ties use ascending order
except where the test explicitly compares two fixed orders.
"""
from argparse import ArgumentParser
from fractions import Fraction
from itertools import combinations, product
import json
from math import gcd
from pathlib import Path


def check(ok, why):
    if not ok:
        raise AssertionError(why)


RHO = 16

def settle(u, b, c):
    total = sum(u)
    w = tuple(RHO * b + RHO * c * t // max(total, c) for t in u)
    allocated = sum(w) - len(w) * RHO * b
    check(min(w) >= RHO*b and allocated <= RHO*c, "shared budget")
    if total <= c:
        check(all(a == RHO*(b + x) for a, x in zip(w, u)), "unsaturated identity")
    else:
        check(allocated > RHO*c - len(w), "flooring loss")
    return w


def first_limit(n, b, c):
    return (n - 1) * (n * b + c) // (n * b) + 1


def select(z, a, eligible):
    # Debit all n weights, including those not presently eligible.
    for i, w in enumerate(a):
        z[i] += w
    winner = max(eligible, key=z.__getitem__)
    z[winner] -= sum(a)
    return winner


def play(a, lengths):
    # r is the creation round. A length equals r+1, regardless of later relays.
    ids = list(range(len(a)))
    z = [0] * len(a)
    choices, authors = [], []
    for length in lengths:
        order = ids.copy()
        for _ in range(length):
            if not order:
                order = ids.copy()
            winner = select(z, a, order)
            choices.append(winner + 1)
            order.remove(winner)
        authors.append(winner + 1)
    return choices, authors, z


def subsets(n):
    # Store sums in a mask table populated in increasing subset order.
    full = 2**n - 1
    plan = [(i, i & (i - 1), (i & -i).bit_length() - 1) for i in range(1, full)]
    return full, plan


def exhaustive(n, b, c, credits):
    """Every ordered pair, nontrivial coalition, and disjoint nonempty K,H.

    Account for a partial last group at every charged step. At a commit
    the last choice counts as a block. At earlier steps in the same group
    the choice counts as a debit only. Thus the block inequality is also
    tested on pending prefixes of a known creation path.
    """
    ids = tuple(range(n))
    full, plan = subsets(n)
    cap = n * b + c
    first = first_limit(n, b, c)
    lead = [(i, j) for i in ids for j in ids if i != j]
    coal = []
    sets = []
    for K in range(1, full):
        k = K.bit_count()
        coal.append((K, n * (k * b + c), k * (n - k) * cap))
        for H in range(1, full):
            if H & K:
                continue
            h = H.bit_count()
            sets.append((K, H, n * h * b, n * (k * b + c),
                         h * (n * k * b + (n - h) * c)))
    check(len(sets) == 3**n - 2 * 2**n + 1, "missing set pair")
    # For these three heights at most 6n charges are possible. Only set sizes
    # and counts enter the relative bound. Cache all integer limits once.
    def relative(k, ell, d):
        v = 1 + d // ell
        return k * v + c * (d + (n - ell) * v) // (n * b)
    sets = [(K, H, left, right, edge,
             [relative(K.bit_count(), H.bit_count(), d) for d in range(6*n+1)])
            for K, H, left, right, edge in sets]
    traces = prefixes = committed = cycles = service = silence = 0
    profiles = set()
    for u in credits:
        a = settle(u, b, c)
        W = sum(a)
        profiles.add(a)
        pair = [(i, j, max(0, a[i] - a[j])) for i, j in lead]
        for lengths in product(range(1, 2 * n + 1), repeat=3):
            traces += 1
            z, N, B = ([0] * n for _ in range(3))
            assigned, blocks, failures = ([0] * full for _ in range(3))
            s = 0
            for end, length in enumerate(lengths, 1):
                enabled = list(ids)
                for j in range(length):
                    if not enabled:
                        enabled = list(ids)
                        cycles += 1
                    p = select(z, a, enabled)
                    enabled.remove(p)
                    s += 1
                    N[p] += 1
                    last = j == length - 1
                    if last:
                        B[p] += 1
                        committed += 1
                    prefixes += 1
                    check(sum(z) == 0 and sum(N) == s and sum(B) == end - 1 + last,
                          "step totals")
                    for i in ids:
                        check(z[i] == s * a[i] - W * N[i], "priority identity")
                        check(abs(z[i]) <= W + s * RHO * c, "headroom")
                        check(n * cap * N[i] >= s * n * b - (n - 1) * cap,
                              "individual lower bound")
                    for i, j2, dw in pair:
                        check(W * (N[i] - N[j2] - 1) <= s * dw, "pairwise lead")
                    if s == first:
                        check(min(N) > 0, "first service")
                        service += 1
                    for mask, smaller, i in plan:
                        assigned[mask] = assigned[smaller] + N[i]
                        blocks[mask] = blocks[smaller] + B[i]
                        failures[mask] = assigned[mask] - blocks[mask]
                    for K, slope, edge in coal:
                        check(n * cap * assigned[K] <= slope * s + edge, "charged turns")
                        if last and failures[K] == s-end:
                            k = K.bit_count()
                            check(failures[K] <= k * end, "no repeated favorite")
                            check(n * (n-k)*b*failures[K] <= n*(k*b+c)*end + k*(n-k)*cap,
                                  "silent favorites bound")
                            check(failures[K] <= relative(k, n-k, end-1),
                                  "integer silence bound")
                            silence += 1
                    # n*l*b*N_K <= n*(kb+c)*N_H + l*(nkb+(n-l)c)
                    # n*[(k+l)b+c]*B_K <= n*(kb+c)*(B+F_H)-n*l*b*F_K+edge.
                    total = sum(B)
                    for K, H, left, right, edge, limit in sets:
                        check(assigned[K] <= limit[assigned[H]], "relative integer bound")
                        check(left * assigned[K] <= right * assigned[H] + edge, "K versus H")
                        check((left + right) * blocks[K] <= right * (total + failures[H])
                              - left * failures[K] + edge, "committed blocks")
    L = 2 * n
    check(traces == len(credits) * L**3 and 2 * prefixes == 3 * traces * (L + 1)
          and committed == 3 * traces, "incomplete enumeration")
    return dict(n=n, b=b, c=c, credit_vectors=len(credits), distinct_weights=len(profiles),
                path_lengths_per_height=[1, L], heights=3, traces=traces,
                charged_prefixes=prefixes, commit_endpoints=committed,
                full_failure_cycles=cycles, prefixes_reaching_delta=service, delta=first,
                silent_eligibility_checks=silence, ordered_pair_checks=len(pair) * prefixes,
                coalition_checks=len(coal) * prefixes,
                disjoint_set_checks=len(sets) * prefixes,
                disjoint_set_checks_at_commits=len(sets) * committed)


def exact_examples():
    w4 = settle([8, 0, 0, 0], 1, 3)
    choices = play(w4, [1] * 6)[0]
    check(w4 == (64, 16, 16, 16) and choices == [1, 2, 1, 3, 1, 4]
          and first_limit(4, 1, 3) == 6, "four-validator example")
    skew = settle([192, 64, 64, 64], 1, 64)
    check(skew == (528, 186, 186, 186), "3:1:1:1")
    w7 = settle([2, 2, 0, 0, 0, 0, 0], 1, 4)
    check(w7 == (48, 48, 16, 16, 16, 16, 16), "shared budget four")
    examples = []
    for omitted in [set(), {7}, {6, 7}]:
        z = [0] * 7
        eligible = list(range(7))
        turns, blocks = [], []
        for _ in range(44):
            p = select(z, w7, eligible)
            turns.append(p + 1)
            if p + 1 in omitted:
                eligible.remove(p)
            else:
                blocks.append(p + 1)
                eligible = list(range(7))
        h = 5 - len(omitted)
        check(not any(z) and sum(i <= 2 for i in turns) == sum(i <= 2 for i in blocks) == 24,
              "old fixed weights and zero starting vector")
        check(len(blocks) == 44 - 4 * len(omitted)
              and Fraction(24, len(blocks)) == Fraction(6, 6 + h), "old author counts")
        examples.append(dict(outside_success_set_size=h, coalition_turns=24,
                             total_turns=len(turns), coalition_blocks=24,
                             total_blocks=len(blocks), eta=str(Fraction(6, 6 + h))))
    # Direct weight share can rise as the realized count falls in a short period.
    short = []
    for u in [(6, 21, 49, 15), (7, 21, 49, 15)]:
        a = settle(u, 1, 3)
        seq = play(a, [1] * 20)[0]
        short.append(dict(work=u, weights=a, member_1_share=str(Fraction(a[0], sum(a))),
                          created=[seq.count(i) for i in range(1, 5)]))
    check([r["created"] for r in short] == [[4, 5, 7, 4], [3, 5, 8, 4]],
          "finite service divergence")
    check(first_limit(7, 1, 3) == 9 and settle([8] * 7, 1, 3) == (22,) * 7,
          "seven-validator rounding")
    return dict(four_weights=w4, first_six=choices, delta_four=6, delta_seven=9,
                old_profile_shared_budget=4, old_profile_compatibility=examples,
                skewed_weights=skew, unused_bonus_ticks=1024 - sum(skew) + 64,
                concentration_fractions=dict(
                    k2_old=str(Fraction(130, 135)), k2_period_slope=str(Fraction(66, 71)),
                    individual_old_min="1/391", individual_period_floor="1/71",
                    old_max_single_at_half="5/17", period_single_slope_at_half="2/5"),
                normalized_weight_and_observed_turns=short)


def finite_200():
    """All nonnegative integer credit vectors totaling at most three and all single omitted turns.

    Each path contains 200 commits. A row with one failure has 201 assignments.
    The two largest counts give the maximum over all two-member sets.
    """
    b, c, E, k, n = 1, 3, 200, 2, 7
    maxima = [0, 0]
    tested = [0, 0]
    vectors = [x for x in product(range(c + 1), repeat=n) if sum(x) <= c]
    for x in vectors:
        w = settle(x, b, c)
        for missing in range(E + 1):
            fail = int(missing != 0)
            lengths = [1] * E
            if fail:
                lengths[missing - 1] = 2
            turns, authors, final = play(w, lengths)
            check(len(authors) == E and len(turns) == E + fail, "200-commit episode")
            degree = sorted((turns.count(j + 1) for j in range(n)), reverse=True)
            maxima[fail] = max(sum(degree[:k]), maxima[fail])
            tested[fail] += 1
    check(len(vectors) == 120 and tested == [120, 24000], "finite grid")
    check(maxima == [100, 101], "finite reset maxima")
    turns, authors, final = play((64, 16, 16, 16, 16, 16, 16), [1, 1, 2] + [1] * 197)
    counts = [turns.count(i) for i in range(1, 8)]
    created = [authors.count(i) for i in range(1, 8)]
    check(turns[:4] == [1, 2, 3, 1] and sum(counts[:2]) == sum(created[:2]) == 101,
          "repeating period counterexample")
    edge = Fraction(k * (n - k), n)
    rates = {}
    for b0, c0 in [(1, 3), (1, 2), (7, 20)]:
        slope = Fraction(k * b0 + c0, n * b0 + c0)
        bound = slope + edge / E
        rates[f"{b0},{c0}"] = dict(slope=str(slope), guaranteed_upper=str(bound),
                                    at_most_half=(2 * bound <= 1))
    return dict(n=n, k=k, b=b, c=c, E=E, no_failure_cases=tested[0],
                one_failure_cases=tested[1], max_turns_no_failure=maxima[0],
                max_turns_one_failure=maxima[1], budget_examples=rates,
                repeating_example=dict(weights=[64, 16, 16, 16, 16, 16, 16], failed_turn=3,
                                       turn_counts=counts, creator_counts=created,
                                       closing_priorities_before_reset=final))


def sharpness():
    # K has members 0..k-1. Pay the full bonus to member 0. Those outside both
    # K and H are omitted whenever selected. Ties are fixed for each trace.
    profiles = steps = failed = 0
    for n in range(2, 10):
        for k in range(1, n):
            for ell in range(1, n - k + 1):
                for b, c in product(range(1, 4), range(1, 7)):
                    for order in [list(range(n)), list(reversed(range(n)))]:
                        a = (b + c,) + (b,) * (n - 1)
                        P = sum(a) // gcd(b, c)
                        z, ref, excluded = [0] * n, [0] * n, set()
                        member = outsiders = 0
                        profiles += 1
                        for t in range(1, 2 * P + 1):
                            p = select(z, a, [i for i in order if i not in excluded])
                            check(p == select(ref, a, order) and z == ref,
                                  "outside omissions changed unrestricted winner")
                            steps += 1
                            if p >= k + ell:
                                failed += 1
                                excluded.add(p)
                            else:
                                excluded.clear()
                                member += int(p < k)
                                outsiders += int(p >= k)
                            if t % P == 0:
                                check(not any(z) and member * sum(a) == t * (k * b + c),
                                      "charged slope")
                                check(member * ell * b == outsiders * (k * b + c), "block slope")
    check(profiles == 4320, "construction count")
    return dict(profiles=profiles, assignments=steps, omissions=failed)


def run_bound():
    traces = checked_runs = 0
    for n in (3, 4, 5):
        for b in (1, 2):
            for c in range(1, 7):
                for bonus in product(range(c + 1), repeat=n):
                    if sum(bonus) > c:
                        continue
                    a = tuple(b + x for x in bonus)
                    choices = play(a, [1] * (2 * sum(a)))[0]
                    for k in range(1, n):
                        for group in combinations(range(1, n + 1), k):
                            R = 0
                            for p in choices:
                                if p in group:
                                    R += 1
                                elif R:
                                    check(n * b * R < 2 * k * (n * b + c), "interior run")
                                    checked_runs += 1
                                    R = 0
                            if R:
                                check(n * b * R < 2 * k * (n * b + c), "final run")
                                checked_runs += 1
                    traces += 1
    return dict(weight_vectors_with_configuration=traces, maximal_runs=checked_runs)


def boundary():
    # Model only. Spent job keys survive settlement and duplicate delivery.
    n, b, c, E = 4, 1, 3, 6
    a = (RHO*b,) * n
    z, counts, seen = [0] * n, [0] * n, set()
    acts, weights, timepath = [], [], []
    offers = {1: ("job0", 0, 8), 7: ("job0", 1, 8), 19: ("job0", 2, 1)}
    for h in range(1, 4 * E + 1):
        weights.append(a)
        p = select(z, a, range(n))
        timepath.append(p + 1)
        if h in offers:
            key, owner, work = offers[h]
            new = key not in seen
            acts.append(new)
            if new:
                seen.add(key)
                counts[owner] += work
        if h % E == 0:
            a = settle(counts, b, c)
            counts, z = [0] * n, [0] * n
    check(acts == [True, False, False], "spent key lost across boundary")
    check(weights == [(16,) * n] * E + [(64, 16, 16, 16)] * E + [(16,) * n] * (2 * E),
          "activation or expiry")
    check(timepath[:E] == timepath[2 * E:3 * E] == timepath[3 * E:], "priority reset")
    return dict(period=E, first_height=1, last_direct_effect=2 * E, admission=acts,
                winner_trace=timepath)


def arithmetic():
    # Commit state is not modified after a relay. A whole cycle selects every
    # validator once, so an implementation can skip many cycles exactly.
    comparisons = 0
    for n, b, c in product((4, 7, 16), (1, 7), (1, 3, 64)):
        for u in ([0] * n, [16] + [0] * (n - 1), list(range(n))):
            a = settle(u, b, c)
            for skip in (0, 1, 3, 129):
                initial = play(a, [1, 3, 1])[2]
                for rem in range(n):
                    _, winners, final = play(a, [1, 3, 1, skip * n + rem + 1])
                    z = [x + skip * (n * y - sum(a)) for x, y in zip(initial, a)]
                    remaining = list(range(n))
                    for _ in range(rem + 1):
                        p = select(z, a, remaining)
                        remaining.remove(p)
                    check(p + 1 == winners[-1] and z == final, "cycle shortcut")
                    comparisons += 1
    return dict(full_cycle_comparisons=comparisons)


def tight_deadlines():
    # For each fixed validator count, baseline and per-period bonus budget,
    # put all bonus on member 1 and break ties in ascending order.
    deadlines = windows = 0
    for n, b, c in product(range(2, 17), range(1, 8), range(1, 65)):
        a = (b + c,) + (b,) * (n - 1)
        limit = first_limit(n, b, c)
        seq = play(a, [1] * limit)[0]
        check(seq.index(n) + 1 == limit, "tight first service")
        deadlines += 1
        # A request at the second height in the period, seen only by n.
        # The omitted charges occur at the first height, before the request.
        if n in (4, 7, 16) and b in (1, 2, 7) and c in (1, 3, 20, 64):
            for E in (limit, 2 * limit + 1, 200):
                cycles = ((E - 1) * b + c - 1) // c
                paths = [n * cycles + 1] + [1] * (E - 1)
                _, first, _ = play(a, paths)
                _, nxt, _ = play(a, [1] * E)
                seq2 = first[1:] + nxt
                check(first == [1] * E and seq2.index(n) + 1 == E + limit - 1,
                      "maximal inclusion horizon")
                windows += 1
    short = play((65, 1, 1, 1), [1] * 20)[0]
    count = [short.count(i) for i in range(1, 5)]
    check(count == [19, 1, 0, 0], "short reset window")
    return dict(first_service_profiles=deadlines, inclusion_profiles=windows,
                stress_example=dict(E=20, b=1, c=64, n=4, delta=52, counts=count))


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, help="read and compare a saved JSON result")
    args = parser.parse_args()
    three = list(product(range(5), repeat=3))
    four = list(product(range(4), repeat=4))
    result = dict(
        version=3, resolution=16, scope="finite scheduling model only",
        examples=exact_examples(), period_boundary=boundary(), cycle_shortcut=arithmetic(), deadlines=tight_deadlines(),
        three=exhaustive(3, 1, 3, three), four=exhaustive(4, 1, 3, four),
        fixed_period=finite_200(), constructions=sharpness(), runs=run_bound(),
    )
    output = json.dumps(result, indent=2, sort_keys=True)
    if args.verify:
        check(json.loads(args.verify.read_bytes()) == json.loads(output), "saved result differs")
        print("Recomputed all finite scheduling checks. Saved JSON matches.")
    else:
        print(output)


if __name__ == "__main__":
    main()

