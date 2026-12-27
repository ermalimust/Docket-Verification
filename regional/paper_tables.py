"""Recalculate the reported regional comparisons. Python 3.11+, standard library.
Per-run quantiles use the nearest rank. Each paired change is formed before
taking the median over four repetitions. Counts are sums, never replications.
"""
import csv, gzip, json, math, statistics, sys
from pathlib import Path
from collections import Counter

BASE = Path(__file__).resolve().parent
med = statistics.median

def need(flag, why):
    if not flag:
        raise ValueError(why)

def rows(path):
    with (BASE / path).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def load(path):
    with gzip.open(path) as f:
        return json.load(f)

def suite(name):
    path, = (BASE / "results").glob(name + "-*")
    return path

def ms(values, p=50):
    return sorted(values)[math.ceil(len(values) * p / 100) - 1] / 1000

def delivery():
    d = suite("long") / "records"
    result = {}
    for r in rows("recount/long-delivery.csv"):
        rep, rate, arm = int(r["rep"]), int(r["rate"]), r["arm"]
        run = load(d / f"{rep}-{rate}-{arm}.json.gz")
        resp = run["Response"]
        n = 24 * rate
        need(len(resp) == n, "denominator")
        obs = {i: b["Us"] for b in run["Blocks"] for i in b["Users"] or []}
        sent = {i: t for i, (t, _, code) in enumerate(resp) if code == 0}
        need(obs.keys() == sent.keys() and len(sent) == int(r["sent"]), "observed set")
        dt = {i: t - sent[i] for i, t in obs.items()}
        metrics = dict(
            sent=len(sent), by=sum(t < 24_000_000 for t in obs.values()),
            p50=ms(dt.values()), p99=ms(dt.values(), 99),
            first=ms([x for i, x in dt.items() if i < n // 4]),
            last=ms([x for i, x in dt.items() if i >= 3 * n // 4]),
            ack=ms([reply-t for t, reply, c in resp if c == 0], 99),
            over2=sum(x >= 2_000_000 for x in dt.values()), max_us=max(dt.values()),
            blocks=sum(b["Us"] < 24_000_000 for b in run["Blocks"]),
        )
        for a, b in (("p50","p50_ms"), ("p99","p99_ms"), ("first","early_p50"),
                     ("last","late_p50"), ("ack","ack_ms"), ("by","observed_in_window")):
            need(metrics[a] == float(r[b]), a)
        result[rate,arm,rep] = metrics
    need(len(result) == 48, "timing inventory")
    groups, pairs = [], []
    for rate in (64, 256, 512):
        runs = {arm: [result[rate,arm,r] for r in range(1,5)] for arm in "PADT"}
        for arm, cells in runs.items():
            def series(k):
                return [c[k] for c in cells]
            by, sent = sum(series("by")), sum(series("sent"))
            groups.append(dict(
                rate=rate, arm=arm, sent_s=med(series("sent")) / 24, by_s=med(series("by")) / 24,
                full=series("sent").count(rate * 24), sent=sent, by=by, late=sent-by,
                missed=96*rate-sent, at_least_2s=sum(series("over2")),
                max_us=max(series("max_us")), higher=sum(c["last"] > c["first"] for c in cells),
                **{k: med(series(k)) for k in ("p50","p99","first","last","ack","blocks")}
            ))
        for base, end in ("PT", "DT", "PA", "AD"):
            match = list(zip(runs[base], runs[end], strict=True))
            diff = [(y["by"]-x["by"])/24 for x,y in match]
            pct = [100*(y["by"]-x["by"])/x["by"] for x,y in match]
            lag = [y["p99"]-x["p99"] for x,y in match]
            pairs.append(dict(rate=rate, base=base, end=end,
                              complete=sum(x["sent"] == y["sent"] == 24*rate for x,y in match),
                              median_s=med(diff), range_s=[min(diff),max(diff)],
                              median_pct=med(pct), median_p99_ms=med(lag), range_p99_ms=[min(lag),max(lag)],
                              lower_rate=sum(x < 0 for x in diff), higher_p99=sum(x > 0 for x in lag)))
    return groups, pairs

def regions(name):
    cities = ("BJ","BJ","SH","SZ")
    def fingerprint(e):
        return tuple(e[k] for k in ("From","To","Request","Path","Length","Digest"))
    edges, cross = Counter(), Counter()
    files = list((suite(name)/"transport").glob("*.json.gz"))
    for path in sorted(files):
        raw = load(path)
        parts = [x for r in raw["roles"] for x in r["links"]]
        hits = [fingerprint(e) for p in parts for e in p["Evidence"] or []]
        inbound = Counter(fingerprint(e) for p in parts for e in p["Exchanges"] or []
                          if e["Side"] == "in" and e["Outcome"] == "ok" and e["Status"] == 200)
        need(len(set(hits)) == len(hits) and not (Counter(hits) - inbound), "peer receipt")
        for i,j,*_ in hits:
            need(i != j and i in range(4) and j in range(4), "validator edge")
            edges[i,j] += 1
            if cities[i] != cities[j]:
                cross["-".join(sorted((cities[i],cities[j])))] += 1
    proof = rows("recount/" + name + "-proof.csv")
    need(len(files) == len(proof) and sum(int(x["proof_ok"]) for x in proof) == edges.total(), "proof coverage")
    return dict(runs=len(files), successes=edges.total(), cross_region=cross.total(),
                pairs=dict(sorted(cross.items())), directions=len(edges))

def recovery():
    m = rows("recount/recovery-attempts.csv")
    extra = rows("recount/locks-attempts.csv")
    trials = [x for x in m+extra if x["case"] == "lock-conflict"]
    need(len(m) == 33 and len(extra) == 6 and len(trials) == 7, "conflict coverage")
    for t in trials:
        need(t["creation"] == "0" and t["decision"] == "2" and
             t["returned_lock_vote_matches_commit"] == t["repeated_precommit_identical"] == "True"
             and t["alternative_hash"] != t["lock_vote_hash"], "conflict")
    cohorts = [t for t in m if t["case"] in ("cohort-fast","mixed-cohort")]
    need(len(cohorts) == 2, "cohorts")
    for c in cohorts:
        voters = set(c["height5_voters"].split())
        need(c["together"] == "3" and c["with_lock"] == "2" and len(voters) == 3
             and c["absent"] not in voters and c["commit_before_return"] == "5"
             and set(c["holders"].split()+[c["nil_precommit"]]) == voters
             and c["decision"] == "1" and c["creation"] == "0", "restored quorum")
    def details(suite_name):
        data = rows("reports/" + suite_name + "/cases.csv")
        return {k: sum(int(x[k]) for x in data)
                for k in ("heights","votes","lock_resumed","quarantined","paired")}
    return dict(matrix=details("recovery"), additional=details("locks"), conflicts=len(trials),
                after_reconnect_ms=[float(c["after_reconnect_ms"]) for c in cohorts],
                withheld_ms={c["case"]: int(c["withheld_ms"]) for c in m if c["withheld_ms"]},
                rolling=next(c["returns"] for c in m if c["case"] == "rolling"))

def compute():
    groups, pairs = delivery()
    return dict(load=groups, paired=pairs, recovery=recovery(),
                proofs={name: regions(name) for name in ("preflight","low","recovery","locks","long")})

if __name__ == "__main__":
    data = compute()
    need(data == json.loads((BASE/"analysis/paper.json").read_bytes()), "paper values changed")
    print("Target Arm  Sent/s    By/s    p99 ms   Full  Unsent  After  First p50  Last p50  >=2s")
    for z in data["load"]:
        print("{rate:6} {arm:3} {sent_s:8.3f} {by_s:8.3f} {p99:9.3f}   {full}/4  {missed:6} {late:6} {first:10.3f} {last:9.3f} {at_least_2s:5}".format(**z))
    for z in data["paired"]:
        if z["end"] == "T":
            print("Paired {rate}/s {end} minus {base}: {median_s:+.3f}/s {median_pct:+.2f}% p99 {median_p99_ms:+.3f} ms".format(**z))
    print("Recovery:",data["recovery"])
    print("Successful peer replies:",data["proofs"])
