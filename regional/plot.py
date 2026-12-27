"""Regenerate the regional figure from the recorded Linux runs.

Run python -B regional/plot.py --output ../regional-figure
from the root of this checkout after installing Matplotlib. The output
directory receives CSV, PDF, SVG and PNG files. No network is required.
"""
import argparse
import csv
import gzip
import hashlib
import io
import json
import statistics
from pathlib import Path

HERE = Path(__file__).resolve().parent
RATES = (64, 256, 512)
ARMS = "PADT"
MED = statistics.median
STYLES = dict(P=("#334b60","s","--"), A=("#ae4b14","^",":"),
              D=("#087769","D","-."), T=("#1263a1","o","-"))

def check(condition, message):
    if not condition:
        raise ValueError(message)

def records():
    series, = (HERE/"results").glob("long-*/records")
    out = []
    for line in (series/"runs.ndjson").read_bytes().splitlines():
        cell = json.loads(line)
        n = cell["rate"] * 24
        data = (series/cell["file"]).read_bytes()
        check(hashlib.sha256(data).hexdigest() == cell["sha256"], "record digest")
        run = json.loads(gzip.decompress(data))
        sent = {i: t for i,(t,a,c) in enumerate(run["Response"]) if c == 0}
        seen = {i: b["Us"] for b in run["Blocks"] for i in b["Users"] or []}
        check(len(run["Response"]) == n and sent.keys() == seen.keys(), "coverage")
        latency = {i: t-sent[i] for i,t in seen.items()}
        row = {k: cell[k] for k in ("index","rep","rate","arm")}
        row.update(planned=n, sent=len(sent), by=sum(t < 24_000_000 for t in seen.values()),
                   p99_ms=sorted(latency.values())[(99*len(sent)+99)//100-1]/1000)
        check(row["p99_ms"] == cell["stats"]["p99_ms"] and
              row["by"] == cell["stats"]["by"], "cell check")
        for q in range(4):
            a = sorted(t for i,t in latency.items() if 4*i//n == q)
            row[f"q{q+1}_n"] = len(a)
            row[f"q{q+1}_p50_ms"] = a[(len(a)-1)//2]/1000
        check(row["q1_p50_ms"] == cell["stats"]["early_p50"] and
              row["q4_p50_ms"] == cell["stats"]["late_p50"], "quarter boundaries")
        out.append(row)
    by = {(z["rep"], z["rate"], z["arm"]):z for z in out}
    check(len(by) == len(out) == 48, "schedule")
    for z in out:
        t = by[z["rep"],z["rate"],"T"]
        z["T_minus_arm_pct"] = 100*(t["by"]-z["by"])/z["by"]
        z["both_full"] = int(t["sent"] == z["sent"] == z["planned"])
    return out

def csv_bytes(rows):
    b = io.StringIO(newline="")
    w = csv.DictWriter(b, fieldnames=list(rows[0]), lineterminator="\n")
    w.writeheader()
    w.writerows(rows)
    return b.getvalue().encode()

def plot(rows, out):
    import matplotlib as mpl
    mpl.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D
    mpl.rcParams.update({
        "font.family":"DejaVu Sans","font.size":7.4,"axes.labelsize":7.55,
        "axes.titlesize":8,"axes.titleweight":"bold","axes.titlelocation":"left",
        "axes.titlepad":6,"axes.labelpad":3,"axes.axisbelow":True,
        "axes.spines.right":False,"axes.spines.top":False,"axes.linewidth":.55,
        "axes.edgecolor":"#637583","text.color":"#192d3e","axes.labelcolor":"#192d3e",
        "xtick.color":"#314657","ytick.color":"#314657","xtick.major.size":2,
        "ytick.major.size":2,"xtick.major.pad":2,"ytick.major.pad":2,
        "xtick.major.width":.55,"ytick.major.width":.55,"xtick.labelsize":7.1,
        "ytick.labelsize":7.1,"legend.frameon":False,"legend.fontsize":7.1,
        "svg.fonttype":"none","svg.hashsalt":"docket-regional","pdf.fonttype":42,
        "ps.fonttype":42,"pdf.compression":9})
    fig, (a,b,c) = plt.subplots(1,3,figsize=(7.12,2.21),gridspec_kw={"width_ratios":[1,1,1.1]})
    fig.subplots_adjust(left=.068, right=.992, bottom=.30, top=.852, wspace=.43)
    for ax in (a,b,c):
        ax.grid(axis="y", color="#dae2e9", linewidth=.48)
    groups = {(r,k): sorted([x for x in rows if x["rate"]==r and x["arm"]==k],
                            key=lambda z:z["rep"]) for r in RATES for k in ARMS}
    a.set_title("(a)  Paired rate change")
    a.set(xlim=(-.51,2.51), ylim=(-7.65,2.15), yticks=(-6,-4,-2,0,2),
          ylabel="T vs. reference (%)",xlabel="Scheduled claims/s")
    a.axhline(0,color="#657888",linewidth=.7)
    for ax in a,b:
        ax.set_xticks(range(3),RATES)
    for j,rate in enumerate(RATES):
        for k,shift in (("P",-.204),("D",.204)):
            group=groups[rate,k]
            color,marker,_=STYLES[k]
            x=j+shift
            changes=[z["T_minus_arm_pct"] for z in group]
            a.hlines(MED(changes),x-.167,x+.167,color=color,lw=1.45,zorder=2)
            for u,z in enumerate(group):
                a.plot(x+(u-1.5)*.104,changes[u],marker=marker,markersize=2.85,
                       markeredgewidth=.72,markerfacecolor=color if z["both_full"] else "white",
                       markeredgecolor=color,linestyle="none",zorder=4)
    b.set_title("(b)  Tail latency")
    b.set(xlim=(-.53,2.53),ylim=(0,2.27),yticks=(0,.5,1,1.5,2),
          ylabel="Observed p99 (s)",xlabel="Scheduled claims/s")
    c.set_title("(c)  Delay at 512/s")
    c.set(xlim=(.67,4.33),ylim=(0,1.54),yticks=(0,.3,.6,.9,1.2,1.5),
          ylabel="Observed p50 (s)",xlabel="Scheduled time (s)")
    c.set_xticks(range(1,5),("0–6","6–12","12–18","18–24"))
    for i,k in enumerate(ARMS):
        color,marker,ls=STYLES[k]
        shift=(i-1.5)*.178
        for j,r in enumerate(RATES):
            ys=[x["p99_ms"]/1000 for x in groups[r,k]]
            m=MED(ys)
            b.errorbar(j+shift,m,yerr=[[m-min(ys)],[max(ys)-m]],marker=marker,
                       color=color,ls="none",elinewidth=.85,markeredgewidth=.7,
                       capsize=1.72,ms=3.36,mfc="white",zorder=3)
        values=[MED([x[f"q{j}_p50_ms"] for x in groups[512,k]])/1000 for j in range(1,5)]
        c.plot([q+(-.16,-.092,.092,.16)[i] for q in range(1,5)],values,marker=marker,
               markersize=3.7,markeredgewidth=.85,markerfacecolor="white",
               color=color,linestyle=ls,linewidth=1.35 if k=="T" else 1.04,zorder=3)
    handles = [Line2D([],[],color=color,marker=marker,ms=3.9,mfc="white",mew=.84,
                      linestyle=ls,lw=1.2) for color,marker,ls in STYLES.values()]
    fig.legend(handles, ("P  Stock + opaque input", "A  Stock + claims",
                         "D  Round-zero hook", "T  Certified rotation"),
               loc="lower center", bbox_to_anchor=(.51,.006), ncol=4, borderaxespad=.15,
               handlelength=2.1,handletextpad=.6,columnspacing=2.4)
    fig.canvas.draw()
    renderer=fig.canvas.get_renderer()
    bb=fig.get_tightbbox(renderer)
    check(bb.x0>=0 and bb.y0>=0 and bb.x1<=7.12 and bb.y1<=2.21,"canvas bounds")
    for ax in a,b,c:
        labels=[z.get_window_extent(renderer) for z in ax.get_xticklabels()]
        check(not any(x.overlaps(y) for x,y in zip(labels,labels[1:])), "overlapping ticks")
    fig.savefig(out/"fig_regional.pdf", metadata={"Creator":"Matplotlib", "CreationDate":None})
    fig.savefig(out/"fig_regional.svg", metadata={"Date":None})
    fig.savefig(out/"fig_regional.png", dpi=240)
    plt.close(fig)

if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output",type=Path,required=True)
    a=p.parse_args()
    a.output.mkdir(parents=True,exist_ok=True)
    series=records()
    src=csv_bytes(series)
    check(src == (HERE/"analysis/figure.csv").read_bytes(), "figure source data")
    (a.output/"figure.csv").write_bytes(src)
    plot(series,a.output)
