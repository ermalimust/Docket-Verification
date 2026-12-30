"""Recreate Figs. 1-4 and S1 and Tables VI and S13 offline with Python 3.11+.

Run from the repository root: python -B precision/reproduce.py --out ../docket-check
Omit --out for a read-only check. Add --pdf for optional typesetting.
"""

import argparse
import csv
import io
import json
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from pathlib import Path
from statistics import median

import recount as observations
from high_rr import check_rr, plot_pairs, sensitivity
from high_rr.paper_preview import preview, svg, tex_document

import plots
import service_bounds
import service_checks
import allocation_checks
import exclusion_gap

ROOT = Path(__file__).resolve().parent
# Hashes of the two tabular environments with a final LF and the TikZ source.
# These are acceptance checks, never inputs to a row or coordinate calculation.
EXPECTED = {
    "table_VI.tex": "e25c762e3f4a98e68495733b17748c913725a41731cb880d834c90b536da2e7f",
    "figure_S1.tex": plot_pairs.FIGURE_DIGEST,
    "table_S13.tex": "81cdadcf2c17c4d0e0f6cc40f8a5caff81288ebd324cce759abf44e5edac38cf",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def ms(us, digits=1, signed=False):
    value = Decimal(str(us)) / 1000
    rounded = value.quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
    return format(rounded, ("+" if signed else "") + ",." + str(digits) + "f")


def table_vi(report):
    """One paired contrast per row. Some 512/s rows share the same four Work runs."""
    out = []
    for study, contrasts in [
        (
            "primary",
            [
                "128_stock",
                "256_stock",
                "512_stock",
                "768_stock",
                "1024_stock",
                "512_rr",
                "512_history",
                "512_recent",
            ],
        ),
        ("additional_rr", ["768", "1024"]),
    ]:
        for key in contrasts:
            offer, _, name = key.partition("_")
            ref = "RR" if name in ("", "rr") else name.title()
            row = report[study][key]
            pairs = row["pairs"]
            require(
                len(pairs) == (8 if study == "additional_rr" else 4 if offer == "512" else 2),
                "pair count for " + key,
            )
            # Count fixed 32 s windows including empty blocks. Subtract within a
            # group before taking the median. Ties do not count as Work wins.
            w = [p["work"]["creator"][-1] for p in pairs]
            b = [p["base"]["creator"][-1] for p in pairs]
            wins = sum(x > y for x, y in zip(w, b, strict=True))
            delta = median(p["work"]["p99_us"] - p["base"]["p99_us"] for p in pairs)
            require(
                [sum(w), sum(b)] == row["creator"]["32"]["counts"]
                and wins == row["creator"]["32"]["difference"]["up"]
                and delta == row["p99_delta_us"]["median"],
                "paired totals " + key,
            )
            out.append([ref, int(offer), len(pairs), sum(w), sum(b), wins, delta])
    return out


def table_s13(report, points, runs):
    """Reconcile all printed columns against the separate, run-level counter."""
    out = []
    by_id = {(int(x["rate"]), int(x["group"]), x["mode"]): x for x in runs}
    for rate, g, first, extra, change in points:
        pair = report["additional_rr"][str(rate)]["pairs"][g - 1]
        label = "Work" if first else "RR"
        require(pair["group"] == g and pair["first"] == label.lower(), "order mismatch")
        row = [rate, g, label]
        for mode, key in [("rr", "base"), ("work", "work")]:
            raw = pair[key]
            run = by_id[rate, g, mode]
            values = [
                raw["reads"],
                raw["p99_us"],
                raw["unsent"],
                raw["creator"][-1],
                raw["all_blocks"],
            ]
            # Every sent request in these particular runs met the schedule-based
            # two-second limit. Check this against a counter that measures misses.
            require(
                values
                == [
                    run["reads"],
                    Decimal(str(run["p99_ms"])) * 1000,
                    run["miss"],
                    run["created"],
                    run["total"],
                ],
                "run count mismatch",
            )
            row.extend(values)
        delta = pair["work"]["p99_us"] - pair["base"]["p99_us"]
        require(delta == change * 1000 and extra == row[11] - row[6], "figure/table mismatch")
        out.append(row + [delta, extra])
    require(len(out) == 16, "Table S13 row count")
    return out


def displayed(rows, number):
    """Format only after differencing. The repeated offer is implicit in the printed S13."""
    result = []
    for row in rows:
        if number == "VI":
            name, r, n, w, b, win, delta = row
            result.append(
                [name, f"{r:,}", str(n), str(w), str(b), str(win), ms(delta, signed=True)]
            )
        else:
            r, g, order = row[:3]
            cells = [f"{r:,}", str(g), order]
            for pos in (3, 8):
                reads, p99, miss, count, total = row[pos : pos + 5]
                cells += [f"{reads:,}", ms(p99, 0), str(miss), f"{count}/{total}"]
            result.append(cells + [ms(row[-2]), str(row[-1])])
    return result


def tabular(formatted, number):
    if number == "VI":
        head = r"""\begin{tabular}{@{}lrrrrrr@{}}
\toprule
Baseline & Offer/s & Pairs & Work & Base & Wins & $\Delta$p99\\"""
        starts = (0, 5, 8)
    else:
        head = r"""\begin{tabular}{@{}rrlrrrr@{\hspace{11pt}}rrrr@{\hspace{11pt}}rr@{}}
\toprule
&&&\multicolumn{4}{c}{RR}&\multicolumn{4}{c}{Work}&\multicolumn{2}{c}{Difference}\\
\cmidrule(r){4-7}\cmidrule(lr){8-11}\cmidrule(l){12-13}
Offer/s & Group & First & Reads & p99 & Miss & Blocks & Reads & p99 & Miss & Blocks & p99 & Created\\"""
        starts = (0, 8)
    lines = [head]
    for i, cells in enumerate(formatted):
        fields = list(cells)
        if i in starts:
            lines.append(r"\midrule")
        elif number == "S13":
            fields[0] = ""
        for j in [-1] if number == "VI" else [-2, -1]:
            fields[j] = "$" + fields[j] + "$"
        lines.append(" & ".join(fields) + r"\\")
    return "\n".join(lines + [r"\bottomrule", r"\end{tabular}", ""])


def csv_text(header, data):
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, lineterminator="\n")
    writer.writerow(header.split())
    writer.writerows(data)
    return stream.getvalue()


def outputs(report, runs, paired):
    points = plot_pairs.points(runs, paired)
    vi = table_vi(report)
    s13 = table_s13(report, points, runs)
    display_vi = displayed(vi, "VI")
    display_s13 = displayed(s13, "S13")
    files = {
        "table_VI.tex": tabular(display_vi, "VI"),
        "figure_S1.tex": plot_pairs.tikz(points),
        "table_S13.tex": tabular(display_s13, "S13"),
    }
    for name, digest in EXPECTED.items():
        require(sha256(files[name].encode()).hexdigest() == digest, "source mismatch: " + name)
    files["table_VI.csv"] = csv_text(
        "baseline offer_per_s pairs work_blocks baseline_blocks wins median_p99_delta_us", vi
    )
    files["table_S13.csv"] = csv_text(
        "offer_per_s group first rr_reads rr_p99_us rr_miss rr_created rr_blocks "
        "work_reads work_p99_us work_miss work_created work_blocks p99_delta_us extra_created",
        s13,
    )
    files["figure_S1.svg"] = svg(points)
    files["index.html"] = preview(display_vi, display_s13, files["figure_S1.svg"])
    files["results.tex"] = tex_document()
    files["sensitivity.json"] = json.dumps(report, indent=2, allow_nan=False) + "\n"
    return files, display_vi, display_s13


def policy_outputs(files, report):
    policy = report["at_512"]
    matrix, html = [], []
    for name in ("Work", "RR", "History", "Recent"):
        values = policy[name.lower()]
        for g, counts in enumerate(values["groups"], 1):
            matrix.append([name, g, *counts])
        counts = values["address_rank"]
        matrix.append([name, "all", *counts])
        cells = [name, *counts, values["created"], values["blocks"]]
        html.append("<tr>" + "".join(f"<td>{v}</td>" for v in cells) + "</tr>")
    files["address_ranks.csv"] = csv_text("policy group rank1 rank2 rank3 rank4", matrix)
    pairs, labels = [], ["group"]
    for tag in ("stock", "work"):
        labels += [tag + "_serialized_bytes", tag + "_distinct_requests"]
    for row in report["bytes_at_1024"]:
        cells = [row["group"]]
        for tag in ("stock", "work"):
            cells += [row[tag]["block_bytes"], row[tag]["distinct_requests"]]
        pairs.append(cells + [row["work_minus_stock_B_per_request"]])
    files["block_bytes.csv"] = csv_text(" ".join(labels + ["delta_B_per_request"]), pairs)
    section = """
<section id="allocation"><h2>Allocation at 512 requests/s</h2>
<p>Each row combines four runs. The first four counts cover the same 60 heights
per run, from 21 to 80. Within each run the beneficiary ranks fourth by address.
The final two columns cover the full 32 seconds in Table VI.</p>
<div><table><thead><tr><th>Policy</th><th colspan="4">Heights 21–80</th>
<th colspan="2">32 seconds</th></tr>
<tr><th></th><th>Rank 1</th><th>Rank 2</th><th>Rank 3</th><th>Rank 4</th>
<th>Rank 4</th><th>All blocks</th></tr></thead><tbody>"""
    section += "".join(html)
    section += """
</tbody></table></div>
<p>Recent follows RR at every common height. History selects by height from a
list of signers after removing the current creator. The JSON gives each sequence,
the incomplete lists and a separate replay with all four signers.</p>
<p><a href="address_ranks.csv">Per-group counts</a> ·
<a href="allocation_checks.json">Observed counts and replayed positions</a> ·
<a href="block_bytes.csv">Block bytes per request at 1,024/s</a></p>
<p><a href="service_bounds.json">Integer maxima</a> ·
<a href="exclusion_gap.json">Exclusions and fixed tie positions</a> ·
<a href="service_checks.json">Service and restart checks</a></p></section>
"""
    html_doc = files["index.html"]
    anchor = '<section id="s1">'
    require(html_doc.count(anchor) == 1, "report anchor")
    files["index.html"] = html_doc.replace(anchor, section + anchor).replace(
        "</nav>", '<a href="#allocation">Address ranks</a></nav>', 1
    )


def recount():
    high = ROOT / "high_rr"
    runs, pairs, summary = check_rr.analyze(high)
    for name, records in [("runs.csv", runs), ("paired.csv", pairs)]:
        require(check_rr.csvout(records) == (high / name).read_bytes(), name + " does not replay")
    require(summary == json.loads((high / "summary.json").read_bytes()), "summary mismatch")
    # A second pass starts from the compressed captures for both allocations.
    return outputs(sensitivity.report(ROOT), runs, pairs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--quiet", action="store_true", help="omit printed rows")
    args = plots.options(parser)
    print("Checking figure data against the original observations...", flush=True)
    tables = observations.all_tables()
    for name in ("attempts", "windows"):
        original = (ROOT / "tables" / (name + ".csv")).read_bytes()
        require(observations.csvdata(tables[name]) == original, "recount mismatch: " + name)
    drawings = plots.sources()
    print("Recounting the original and additional deployments separately...", flush=True)
    files, vi, s13 = recount()
    print("Checking integer limits, constructed paths and measured service...", flush=True)
    for module in (service_bounds, service_checks, exclusion_gap, allocation_checks):
        report = module.report()
        files[module.__name__ + ".json"] = (
            json.dumps(report, sort_keys=True, indent=2, allow_nan=False) + "\n"
        )
        if module is allocation_checks:
            policy_outputs(files, report)
    print("Matched the four rank vectors, 240 History choices and 480 labeled permutations.")
    print("Checked the exclusion example and two pairs of block-byte counts.")
    print("Matched 360 grid maxima, 583,200 prefix witnesses and 4,860 inclusion thresholds.")
    print("Recounted the creator and subject counts, paired delays and 25 complete stop trials.")
    require(files["figure_S1.tex"].encode() == drawings["fig/rrpairs.tex"], "Fig. S1 mismatch")
    if not args.quiet:
        for title, rows in [
            ("Table VI   Baseline Offer/s Pairs Work Base Wins Delta-p99(ms)", vi),
            (
                "Table S13  Offer/s Group First  RR and Work (Reads p99 Miss Blocks)  Delta-p99(ms) Extra",
                s13,
            ),
        ]:
            print(title)
            for row in rows:
                print("  ".join(row))
    print("Matched Table VI (10 rows), Fig. S1 (16 pairs) and Table S13 (16 rows).")
    if args.pdf:
        files["index.html"] = files["index.html"].replace(
            "</nav>",
            '<a href="Docket_Figures.pdf">Five figures (PDF)</a>'
            '<a href="results.pdf">Paired results (PDF)</a></nav>',
            1,
        )
    result = {name: body.encode() for name, body in files.items()}
    plots.export(args, result | drawings, (*plots.STEMS, "results"))
    if args.out:
        print("Open", args.out / "index.html")


if __name__ == "__main__":
    main()
