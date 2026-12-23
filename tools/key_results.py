"""Print the evidence behind the new recovery, load and prototype tables.
Standard library only. This is a numerical reader, not a signature verifier.
Use tools/verify_saved.py first to validate the recorded traces and summaries.
"""
from pathlib import Path
from statistics import median
from decimal import Decimal, ROUND_HALF_UP
import csv, json, math

ROOT = Path(__file__).resolve().parents[1] / "evidence"
FINAL = ROOT / "final"

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def load(p):
    return json.loads(p.read_bytes())

def rows(p):
    with p.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))

def column(data, field):
    return [int(r[field]) for r in data]

def recovery():
    saved = load(ROOT / "recovery3" / "combined.json")
    print("Frozen validator", saved["validator"])
    print("Group          Completed/planned   Heights  Replica-height checks")
    for group, u in [*saved["by_campaign"].items(), ("total", saved["total"])]:
        print(f"{group:15} {u['completed']:4}/{u['planned']:<4} {u['heights']:12} {u['peer_states']:20}")
    matrix = saved["by_campaign"]["final"]
    print("Matrix only:", matrix["locks_with_prevotes"], "locks with signed prevote evidence,",
          matrix["identical_repeat"], "identical repeated precommits,",
          matrix["quarantined"], "initial refusals")
    print("Rolling signed returns:", saved["by_campaign"]["rolling"]["confirmed_returns"])
    print("Recovered cohort members across the two outage groups:", saved["total"]["quorum_nodes"])

def show(x, digits=2):
    # Decimal half ties in the paper go away from zero.
    return str(Decimal(str(round(x,6))).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP))

def rates(x):
    return {int(r["rep"]):round(int(r["by"])/int(r["seconds"]),6) for r in x}

def timing(name):
    path = FINAL / name
    traces = [json.loads(line) for line in (path / "runs.ndjson").read_bytes().splitlines()]
    require(load(path / "plan.json")["order"] == [[t[k] for k in ("rep","rate","arm","seconds")]
                                                 for t in traces], "order or missing attempts")
    summary = rows(path / "runs.csv")
    passed = [t for t in traces if t["status"] == "ok"]
    require(len(passed) == len(summary), "reported runs")
    for r, t in zip(summary, passed):
        require(all(r[k] == str(t[k]) for k in ("rate","arm","rep","seconds")), "run identity")
        for k in ("by","observed","sent","planned","ok_waiting","rejected","unknown","ok","after_window"):
            require(int(r[k]) == t["stats"][k], "inconsistent count for "+k)
        require(int(r["planned"]) == int(r["seconds"])*int(r["rate"]), "schedule")
        require(int(r["ok"])+int(r["rejected"])+int(r["unknown"]) == int(r["sent"]), "responses")
        require(int(r["by"])+int(r["after_window"]) == int(r["observed"]), "observations")
    print("\n", name, "attempted", len(traces), "with data", len(passed))
    print("Target Arm   n Scheduled    Sent    OK   Neg  Unk   ByEnd   Total   Rate/s   p99ms Pending")
    print("Counts are totals. Rate, conditional p99 and accepted-but-unseen counts are medians.")
    for rate in sorted(set(column(summary, "rate"))):
        arms = {}
        for a in "PADT":
            group = [r for r in summary if int(r["rate"]) == rate and r["arm"] == a]
            v = rates(group)
            require(v and len(v) == len(group), "missing arm or duplicate repetition")
            arms[a] = v
            p99 = [float(r["p99_ms"]) for r in group if r["p99_ms"]]
            tail = f"{median(p99):.1f}" if p99 else "-"
            cnt = [sum(column(group,k)) for k in ("planned","sent","ok","rejected","unknown","by","observed")]
            print(f"{rate:6}  {a}  {len(v):3} {cnt[0]:9} {cnt[1]:7} {cnt[2]:6} {cnt[3]:5} {cnt[4]:4}"
                  f" {cnt[5]:7} {cnt[6]:7} {show(median(v.values())):>8} {tail:>7} {median(column(group,'ok_waiting')):7.1f}")
        if rate == 512:
            for a in "PD":
                ref, trial = arms[a], arms["T"]
                reps = sorted(ref.keys() & trial.keys())
                d = [trial[j]-ref[j] for j in reps]
                pct = [100*(trial[j]/ref[j]-1) for j in reps if ref[j] > 0]
                print(f"  T minus {a}, median paired change {show(median(d))}/s, {show(median(pct),1)}%."
                      f" Lower in {sum(y<0 for y in d)}/{len(d)} pairs.")

def first_attempt():
    folder = FINAL / 'long-initial'
    planned = load(folder/'plan.json')['order']
    tried = [json.loads(line) for line in (folder/'runs.ndjson').read_bytes().splitlines()]
    require(planned[:len(tried)] == [[t[k] for k in ('rep','rate','arm','seconds')] for t in tried], 'initial campaign order')
    print("\nInterrupted first 24-second series (reported separately)")
    print(len(planned), "planned,", len(tried), "attempted,", len(planned)-len(tried), "not started")
    for rate in (64,256,512):
        cells = []
        for arm in 'PADT':
            group = [t for t in tried if t['arm'] == arm and t['rate'] == rate]
            done = [t['stats']['by']/t['seconds'] for t in group if t['status'] == 'ok']
            score = show(median(done)) if done else '-'
            cells.append(f"{arm} {len(done)}/{len(group)} at {score}/s")
        print(rate, *cells, sep="  ")

def separate():
    q = rows(FINAL / "count" / "runs.csv")
    print("\nSeparate metered networks at 64/s, median claim checks per scheduled input per replica")
    for a in "ADT":
        x = [int(r["calls"])/(4*int(r["planned"])) for r in q if r["arm"] == a and r["rate"] == "64"]
        print(a, show(median(x)), "from", len(x), "networks")
    print("\nSigned prototype, seven replicas with independent arrivals")
    z = rows(FINAL / "local" / "runs.csv")
    speeds = {}
    for a in "GL":
        group = [r for r in z if r["arm"] == a]
        per_rep = {r["rep"]:(int(r["end"])-int(r["start"]))/float(r["dt"]) for r in group}
        require(per_rep and len(per_rep) == len(group), "prototype pairs")
        require(all(math.isclose(per_rep[r["rep"]], float(r["block_s"]), abs_tol=0.000001) for r in group),
                "height arithmetic")
        speeds[a] = per_rep
        adm = [int(r["admitted"])/float(r["dt"]) for r in group]
        print(f"{a} median {show(median(per_rep.values()))} heights/s, {show(median(adm))} admissions/s")
    g, l = speeds["G"], speeds["L"]
    keys = g.keys() & l.keys()
    print(f"L lower in {sum(l[j]<g[j] for j in keys)}/{len(keys)} paired height rates")

if __name__ == "__main__":
    recovery()
    for window in ("main", "long"):
        timing(window)
    first_attempt()
    separate()
