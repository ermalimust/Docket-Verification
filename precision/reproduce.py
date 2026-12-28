"""Recreate Table VI, Fig. S1 and Table S13 offline using Python 3.11+.

Run from the repository root: python -B precision/reproduce.py --out ../docket-check
Omit --out for a read-only check. Add --pdf for optional typesetting.
"""

import argparse
import csv
import io
import json
import shutil
import subprocess
import sys
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from hashlib import sha256
from pathlib import Path
from statistics import median

from high_rr import check_rr, plot_pairs, sensitivity
from high_rr.paper_preview import preview, svg, tex_document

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


def recount():
    high = ROOT / "high_rr"
    runs, pairs, summary = check_rr.analyze(high)
    for name, records in [("runs.csv", runs), ("paired.csv", pairs)]:
        require(check_rr.csvout(records) == (high / name).read_bytes(), name + " does not replay")
    require(summary == json.loads((high / "summary.json").read_bytes()), "summary mismatch")
    # A second pass starts from the compressed captures for both allocations.
    return outputs(sensitivity.report(ROOT), runs, pairs)


def typeset(files, engine):
    with tempfile.TemporaryDirectory(prefix="docket-tex-") as tmp:
        work = Path(tmp)
        for name, value in files.items():
            if name.endswith(".tex"):
                (work / name).write_bytes(value.encode())
        job = subprocess.run(
            [
                engine,
                "-no-shell-escape",
                "-halt-on-error",
                "-file-line-error",
                "-interaction=nonstopmode",
                "results.tex",
            ],
            cwd=work,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        log = job.stdout.decode("utf8", "replace")
        if job.returncode or "Overfull" in log or "Missing character:" in log:
            raise RuntimeError("Check pdfLaTeX, geometry, TikZ and booktabs.\n" + log[-2100:])
        return (work / "results.pdf").read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="new directory outside precision/ for the report")
    parser.add_argument("--pdf", action="store_true", help="also typeset results.pdf with pdfLaTeX")
    parser.add_argument("--quiet", action="store_true", help="omit printed rows")
    args = parser.parse_args()
    if sys.version_info < (3, 11) or sys.flags.optimize:
        parser.error("Use Python 3.11 or newer without -O.")
    if args.out:
        args.out = args.out.resolve()
        if args.out.exists() or args.out.is_relative_to(ROOT):
            parser.error("Choose a new directory outside precision/. No files will be overwritten.")
    if args.pdf and (not args.out or not shutil.which("pdflatex")):
        parser.error("--pdf needs --out and pdfLaTeX on PATH.")
    print("Recounting the original and additional deployments separately...", flush=True)
    files, vi, s13 = recount()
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
    if args.out:
        result = {name: body.encode() for name, body in files.items()}
        if args.pdf:
            result["results.pdf"] = typeset(files, shutil.which("pdflatex"))
        args.out.mkdir(parents=True, exist_ok=False)
        for name, content in result.items():
            with (args.out / name).open("xb") as stream:
                stream.write(content)
        print("Open", args.out / "index.html")


if __name__ == "__main__":
    main()
