"""Regenerate the body of Table S19 and the paired signature-cost calculations."""
import json
import statistics as st
from pathlib import Path
import report

HERE = Path(__file__).resolve().parent


def rows(root=HERE / "tables"):
    data = json.loads((root / "detail.json").read_bytes())
    a = report.reduce(data)
    runs = a["trials"]
    report.require(len(runs) == 36 and len(a["matched"]) == 12, "trial count")
    output = []
    for rate in (1024, 1536, 2048, 4096):
        if output:
            output.append(r"\midrule")
        for tag, label in (("P", "Stock"), ("W", "Off"), ("C", "On")):
            sample = [r for r in runs if r["rate"] == rate and r["arm"] == tag]
            report.require(sorted(r["position"] for r in sample) == [1, 2, 3], "rotation")
            def med(k):
                return st.median(t[k] for t in sample)
            line = [str(rate) if tag == "P" else "", label, f'{med("read_s"):.1f}',
                    f'{med("lag_ms_99") / 1000:.3f}', f'{med("post_pct"):.2f}',
                    f'{med("plan_pct"):.2f}', f'{med("follow_pct"):.2f}',
                    str(sum(t["over"] for t in sample))]
            output.append(" & ".join(line) + r" \\")
    return "\n".join(output), a


if __name__ == "__main__":
    body, a = rows()
    print(body)
    print("For each triple, compare Work with caching on against Work with caching off.")
    for key in ("read_gain_pct", "lag99_saving_pct", "checks_saving_pct",
                "predicate_time_saving_pct"):
        values = [t[key] for t in a["matched"]]
        print(key, "range", round(min(values), 4), round(max(values), 4))
    for tag in "WC":
        trials = [t for t in a["trials"] if t["arm"] == tag]
        print(tag, "calls, hits, checks", *(sum(t[k] for t in trials)
                                           for k in ("Calls", "Hits", "actual")))
        for rate in (1024, 1536, 2048, 4096):
            g = [t for t in trials if t["rate"] == rate]
            print(rate, "median checks per finalized claim per replica",
                  round(st.median(t["checks_per_replica_item"] for t in g), 5),
                  "96 s passes", sum(t["pass96"] for t in g) if rate <= 1536 else "n/a")
