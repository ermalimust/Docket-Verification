"""Examples separating proportional service, an upper limit and its attainment.

Run python -B precision/exclusion_gap.py. No network input is needed.
The long-period example tracks charges, including unsuccessful ones.
"""
import json
from math import comb


def check(condition, message):
    if not condition:
        raise ValueError(message)


def discrepancy(scale):
    """Within one period, member 1 is silent and all peers succeed."""
    weights = [4 * scale, scale, scale, scale]
    counts, z = [0] * 4, [0] * 4
    samples = []
    for height in range(1, 4097):
        eligible = set(range(4))
        word = []
        while eligible:
            z = [p + w for p, w in zip(z, weights, strict=True)]
            i = min(eligible, key=lambda a: (-z[a], a))
            word.append(i + 1)
            counts[i] += 1
            z[i] -= sum(weights)
            eligible.remove(i)
            if i != 0:
                break
        check(word == [1, 2 + (height - 1) % 3], "charged pair")
        check(sum(z) == 0 and z[0] == scale * height, "priority")
        check(max(z[1:]) == scale * (2 * height - 7 * (height // 3)), "peer priority")
        if height == 7:
            check(counts[1] == 3 and sum(counts) == 14, "upper quota example")
        if height % 3 == 0:
            u = height // 3
            check(counts == [3 * u, u, u, u], "counts")
            excess = [7 * t - 6 * u * (w // scale) for t, w in zip(counts, weights, strict=True)]
            check(excess == [-3 * u, u, u, u], "seven times discrepancy")
            if height in (3, 6, 21, 42, 210, 420, 4095):
                samples.append(dict(heights=height, charged=sum(counts), counts=counts[:],
                                    seven_times_excess=excess))
    return samples


def fixed_order(scale):
    """Two commits, b=1, c=4, one target and three peers that always succeed.

    To create both blocks the target must win both initial choices: an earlier
    failed target cannot return before a peer succeeds. Enumerate successful
    choices at both heights over the whole integer bonus simplex.
    """
    best = [0] * 4
    vectors, cap = 0, 4 * scale
    for a in range(cap + 1):
        for b in range(cap - a + 1):
            for c in range(cap - a - b + 1):
                for d in range(cap - a - b - c + 1):
                    vectors += 1
                    w = [a + scale, b + scale, c + scale, d + scale]
                    first = w.index(max(w))
                    second_score = [2 * x for x in w]
                    second_score[first] -= sum(w)
                    second = second_score.index(max(second_score))
                    best[second] = max(best[second], 1)
                    best[first] = max(best[first], 1 + int(first == second))
    check(vectors == comb(cap + 4, 4), "integer bonus vectors")
    check(best == [2, 1, 1, 1], "extremum by fixed rank")
    return dict(scale=scale, vectors=vectors, max_by_rank=best)


def report():
    samples = discrepancy(1)
    check(discrepancy(16) == samples, "common scaling")
    return dict(gap=dict(max_heights=4096, triples_per_scale=1365, scales=[1, 16], samples=samples),
                fixed_ranks=[fixed_order(s) for s in (1, 16)])


if __name__ == "__main__":
    print(json.dumps(report(), indent=2))
