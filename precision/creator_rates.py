"""Offline checks for observed creator rates, local p99 gaps and service examples.

Python 3.11+, standard library. Run python -B precision/creator_rates.py
from the repository root. --json emits all denominators and paths without
writing any files. An optional directory selects the public precision tree.
Run verify_all.py --build as documented for native signature and block replay.
"""
import argparse
import base64
from collections import Counter
import csv
from fractions import Fraction as Fr
import gzip
import hashlib
import json
from pathlib import Path
import statistics
import sys


def require(test, desc):
    if not test:
        raise ValueError(desc)


def unpack(file, digest):
    raw = file.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == digest, 'input hash: ' + file.name)
    return json.loads(gzip.decompress(raw))


def block_rates(created, blocks, seconds):
    """Count all blocks at ingress, including empty blocks, with the same time denominator."""
    require(seconds > 0 and 0 <= created <= blocks and blocks > 0, 'invalid counts or duration')
    share = Fr(created, blocks)
    total = Fr(blocks, seconds)
    require(share * total == Fr(created, seconds), 'creator rate identity')
    return {'share_percent': round(float(100 * share), 6),
            'total_per_second': float(total)}


def regional(path):
    """Select the same highest address within each matched group at each load."""
    comparison = {'stock': 'Stock', 'rr': 'RR', 'app': 'Validate', 'work': 'Work'}
    curves = {k + str(rate): comparison[k]
              for k in ('stock', 'work') for rate in (128, 256, 768, 1024)}
    counts = {}
    for suite, tags in [('compare', comparison), ('curve', curves)]:
        base = path / 'data' / suite
        for line in (base / 'runs.ndjson').read_text(encoding='utf8').splitlines():
            run = json.loads(line)
            cfg = run['cell']
            if cfg['tag'] not in tags:
                continue
            name = tags[cfg['tag']]
            rate = cfg['rate']
            group = run['group']
            arm = {'Stock': 'P', 'Validate': 'A', 'RR': 'T', 'Work': 'T'}[name]
            require(run['status'] == 'ok' and cfg['profile'] == 'mixed' and cfg['n'] == 4
                    and cfg['case'] == 'clean' and cfg['seconds'] == 32 and cfg['arm'] == arm
                    and cfg['period'] == 20 and cfg['budget'] == 3, 'design')
            require(rate == 512 if suite == 'compare' else cfg['tag'].endswith(str(rate)),
                    'offer label')
            fixture = unpack(base / f'input-{group}.json.gz', run['fixture'])
            genesis = json.loads(base64.b64decode(fixture['Genesis']))
            order = sorted(v['address'] for v in genesis['validators'])
            users = Counter(fixture['subjects'])
            favored = order[-1]
            require(len(order) == 4 and set(order) == set(users)
                    and [users[a] for a in order] == [1, 1, 1, 3], 'beneficiary')
            cell = counts.setdefault((rate, group), {'input': run['fixture'], 'policies': {}})
            require(cell['input'] == run['fixture'] and name not in cell['policies'], 'pairing')
            data = unpack(base / run['file'], run['sha256'])
            # Us is elapsed time of the first read at ingress, not a proposal time.
            blocks = [b for b in data['Blocks'] if 0 <= b['Us'] <= 32_000_000]
            require(blocks and all(b['Author'] == b['Wire']['header']['proposer_address']
                    and b['Round'] == 0 and b['Author'] in order for b in blocks),
                    'header or round')
            require(all(a['Height'] + 1 == b['Height'] and a['Us'] <= b['Us']
                        for a, b in zip(blocks, blocks[1:])), 'duplicate or skipped read')
            k = sum(b['Author'] == favored for b in blocks)
            groups = {}
            for b in blocks:
                period = (b['Height'] - 1) // cfg['period']
                if period > 0:
                    groups.setdefault(period, []).append(b)
            full = [g for g in groups.values() if len(g) == cfg['period']]
            cell['policies'][name] = {
                'created': k, 'blocks': len(blocks), 'per_second': k / cfg['seconds'],
                **block_rates(k, len(blocks), cfg['seconds']),
                'created_with_users': sum(b['Author'] == favored and bool(b['Users']) for b in blocks),
                'median_bytes': statistics.median(b['Bytes'] for b in blocks),
                'full_periods_after_settlement': len(full),
                'created_in_those_periods': sum(b['Author'] == favored for g in full for b in g)
            }

    design = {128: 2, 256: 2, 512: 4, 768: 2, 1024: 2}
    require(set(counts) == {(r, g) for r, n in design.items() for g in range(1, n + 1)},
            'missing group or unexpected trial')
    summary = {}
    for rate, n in design.items():
        sets = [counts[rate, g]['policies'] for g in range(1, n + 1)]
        policies = ['Work', 'Stock'] + (['Validate', 'RR'] if rate == 512 else [])
        require(all(s.keys() == set(policies) for s in sets), 'conditions')
        result = {'windows': sets, 'pooled': {}}
        for name in policies:
            runs = [s[name] for s in sets]
            k = sum(r['created'] for r in runs)
            total_blocks = sum(r['blocks'] for r in runs)
            result['pooled'][name] = {
                'created': k, 'seconds': 32 * n, 'per_second': k / (32 * n),
                'created_with_users': sum(r['created_with_users'] for r in runs),
                'all_blocks': total_blocks,
                **block_rates(k, total_blocks, 32 * n)
            }
            if rate == 512 and name == 'Work':
                require(sum(r['full_periods_after_settlement'] for r in runs) == 12 and
                        sum(r['created_in_those_periods'] for r in runs) == 89,
                        'complete post-settlement periods')
        x = result['pooled']
        result['relative_percent'] = round(100 * (x['Work']['created'] / x['Stock']['created'] - 1), 6)
        result['work_minus_stock'] = [s['Work']['created'] - s['Stock']['created'] for s in sets]
        if 'RR' in x:
            result['work_minus_rr'] = [s['Work']['created'] - s['RR']['created'] for s in sets]
            result['work_vs_rr_percent'] = round(float(100 * (Fr(x['Work']['created'], x['RR']['created']) - 1)), 6)
        summary[str(rate)] = result
    return summary


def local(path):
    """Recompute the repeat's two matched gaps from raw dispatch and read times."""
    sys.path.insert(0, str(path / 'repeat'))
    import verify_local
    repeat = path / 'repeat'
    entries, _, _ = verify_local.recount('repeat', repeat / 'data', repeat / 'replay.json')
    with (repeat / 'observations.csv').open(encoding='utf8', newline='') as f:
        reported = {int(t['index']): t for t in csv.DictReader(f) if t['session'] == 'repeat'}
    matched = {}
    for t in entries:
        if int(t['rate']) != 1024:
            continue
        key = int(t['group']), t['policy']
        stored = reported[int(t['index'])]
        p99 = Fr(str(t['lag_ms_99'])) * 1000
        require(key not in matched and p99.denominator == 1 and int(t['completed']) == 1
                and p99 == Fr(stored['lag_ms_99']) * 1000 and stored['policy'] == key[1]
                and int(stored['group']) == key[0] and int(stored['rate']) == 1024,
                'local p99 or matching')
        matched[key] = int(p99)
    require(len(matched) == 6, 'expected two triplets')
    out = []
    for g in (1, 2):
        s, v, w = [matched[g, k] for k in ('Stock', 'Validate', 'Work')]
        require(w > s, 'positive Work versus Stock gap')
        ratio = Fr(w - v, w - s)
        out.append(dict(group=g, stock_us=s, validate_us=v, work_us=w,
                        gap_work_validate_us=w-v, gap_work_stock_us=w-s,
                        percent=round(float(100 * ratio), 6)))
    return out

def examples(path):
    """Repeat the selector from a zero-priority period, with one-based ranks."""
    sys.path.insert(0, str(path / 'math'))
    import period_check as pc
    import silent_patterns as sp

    def trace(c, silent):
        a = pc.settle([c] + [0] * 6, 1, c)
        require(a == (16 * (1 + c),) + (16,) * 6, 'settled weights')
        z = [0] * 7
        events, states = [], []
        for _ in range(20):
            pool = list(range(7))
            block = []
            while pool:
                winner = pc.select(z, a, pool)
                pool.remove(winner)
                block.append(winner + 1)
                if winner + 1 not in silent:
                    break
            events.append(block)
            require(all(t % 16 == 0 for t in z), 'normalized priorities')
            states.append([t // 16 for t in z])
        turns, authors, end = pc.play(a, [len(e) for e in events])
        require(turns == sum(events, []) and end == z and authors == [e[-1] for e in events],
                'charged replay')
        return dict(paths=[''.join(map(str, e)) for e in events],
                    blocks_by_first_two=sum(i <= 2 for i in authors), failures=len(turns) - 20,
                    affected=sum(len(e) > 1 for e in events)), states

    pair, states = trace(3, {3, 4})
    require(pair['blocks_by_first_two'] == 13 == int(Fr(5 * 20, 8) + Fr(39, 28)), 'block bound')
    require(pair['paths'] == (['1', '2', '31', '45', '1', '6', '7', '1'] * 3)[:20]
            and states[7] == states[15] == [0] * 7, 'eight-block return')
    pair['after_eight'] = states[7]
    result = {'pair_1_2_others_3_4_silent': pair}
    for c, lead, cycle, failed in [
            (3, ['123', '14', '5', '16', '7'], ['123', '14', '15', '16', '7'], 19),
            (2, ['123', '4', '15', '6', '7'], ['123', '14', '15', '6', '7'], 15)]:
        obs, states = trace(c, {1, 2})
        require(obs['paths'] == lead + cycle * 3 and
                all(states[i] == [6] + [-1] * 6 for i in (4, 9, 14, 19)), 'five-block return')
        independent = sp.check(7, 1 + c, 2, 3, lead, cycle, [0] * 7)
        require(independent[:2] == (failed, obs['affected']) and
                obs['failures'] == failed, 'omissions')
        obs['after_five'] = states[4]
        # Remove the final successful charge. The other five members
        # together have at most 19 charges in this truncated prefix.
        d = len(obs['paths']) - 1
        v = 1 + d // 5
        obs['integer_bound'] = min(2 * len(obs['paths']), 2 * v + c * (d + 2 * v) // 7)
        require(obs['integer_bound'] == failed, 'tight silence bound')
        result['silent_1_2_c' + str(c)] = obs
    return result


def recompute(root):
    return {'creator_windows': regional(root), 'local_1024': local(root),
            'examples': examples(root)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, nargs='?', default=Path(__file__).resolve().parent)
    parser.add_argument('--json', action='store_true', help='print checked results as JSON')
    args = parser.parse_args()
    require(sys.flags.optimize == 0, 'run without -O')
    sys.dont_write_bytecode = True
    root = args.root.resolve()
    data = recompute(root)
    require(data == json.loads((root / 'creator_rates.json').read_bytes()), 'published report')
    if args.json:
        print(json.dumps(data, indent=2))
        return
    print('Ingress windows | same-address blocks / all blocks by group, then pooled rates')
    for rate, group in data['creator_windows'].items():
        print(rate, 'requests/s')
        for name, pooled in group['pooled'].items():
            windows = ' '.join(str(v[name]['created']) + '/' + str(v[name]['blocks'])
                               for v in group['windows'])
            print(f"  {name:8} {windows:24} {pooled['seconds']} s pooled | "
                  f"share {pooled['created']}/{pooled['all_blocks']} = {pooled['share_percent']:.2f}% | "
                  f"total {pooled['total_per_second']:.6f} blocks/s | "
                  f"creator {pooled['per_second']:.6f} blocks/s "
                  f"({pooled['created_with_users']} blocks with user work)")
        print(f"  Work vs Stock: {group['relative_percent']:+.2f}%")
        if 'work_vs_rr_percent' in group:
            print(f"  Work vs RR: {group['work_vs_rr_percent']:+.2f}%, "
                  f"creator-count differences {group['work_minus_rr']}")
    print('Local repeat at 1024/s | (Work - Validate) / (Work - Stock), p99 in microseconds')
    for r in data['local_1024']:
        print(f"  group {r['group']}: {r['gap_work_validate_us']}/{r['gap_work_stock_us']}"
              f" = {r['percent']:.2f}%")
    print('Twenty-block examples | charged ranks at each height')
    for name, row in data['examples'].items():
        print(' ', name, ' '.join(row['paths']))
        print('  first pair created', row['blocks_by_first_two'], 'blocks, failed turns:', row['failures'])


if __name__ == '__main__':
    main()
