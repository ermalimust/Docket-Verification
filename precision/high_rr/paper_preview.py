"""Render the same verified rows for a browser or a local LaTeX installation."""

from decimal import ROUND_HALF_UP, Decimal
from html import escape


def svg(points):
    # The TikZ source is canonical. This script-free preview uses identical data.
    items = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 900 758" '
        'role="img" aria-labelledby="title description">',
        '<title id="title">Figure S1. Work minus round robin</title>',
        '<desc id="description">Beneficiary block gains and changes in request p99 for '
        "eight paired groups at each of two offers. Values are also in Table S13.</desc>",
        '<rect width="900" height="758" fill="white"/>',
        '<g font-family="Arial,sans-serif" font-size="15" fill="#1d3446">',
    ]

    def label(x, y, text, anchor="middle", bold=False):
        weight = 700 if bold else 400
        items.append(
            f'<text x="{x}" y="{y}" text-anchor="{anchor}" '
            f'font-weight="{weight}">{escape(text)}</text>'
        )

    def line(x, y, x2, y2, color, width=1):
        items.append(
            f'<line x1="{x}" y1="{y}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{width}"/>'
        )

    def symbol(x, y, first):
        if first:
            items.append(f'<circle cx="{x}" cy="{y}" r="4.8" fill="#1d3446"/>')
        else:
            items.append(
                f'<path d="M{x} {y - 6}l6 6 -6 6 -6 -6Z" stroke="#007070" '
                'stroke-width="2" fill="white"/>'
            )

    label(211, 28, "Extra blocks", bold=True)
    label(610, 28, "Change in p99 (ms)", bold=True)
    for start, step, ticks in [(95, 29, range(0, 9, 2)), (610, 0.45, range(-400, 401, 200))]:
        for v in ticks:
            x = start + step * v
            label(x, 55, f"{v:+}" if v > 0 and start == 610 else str(v))
            for top in (88, 407):
                line(x, top + 13, x, top + 291, "#64767f" if v == 0 else "#ccd7db")
    for rate, top in ((768, 88), (1024, 407)):
        label(25, top, f"{rate:,} requests/s", "start", True)
        line(180, top - 5, 875, top - 5, "#ccd7db")
    for rate, g, first, extra, delta in points:
        y = (119 if rate == 768 else 438) + 35 * (g - 1)
        label(42, y + 5, str(g))
        color = "#1d3446" if first else "#007070"
        for zero, x in [(95, 95 + 29 * extra), (610, 610 + round(float(delta) * 0.45, 4))]:
            line(zero, y, x, y, color, 2)
            symbol(x, y, first)
        label(
            875, y + 5, format(delta.quantize(Decimal(".1"), rounding=ROUND_HALF_UP), "+.1f"), "end"
        )
    symbol(325, 732, True)
    label(342, 737, "Work first", "start")
    symbol(468, 732, False)
    label(485, 737, "RR first", "start")
    return "\n".join(items + ["</g>", "</svg>", ""])


def preview(vi, s13, figure):
    def body(table, breaks):
        parts = []
        for i, row in enumerate(table):
            cls = ' class="split"' if i in breaks else ""
            cells = "".join("<td>" + escape(text) + "</td>" for text in row)
            parts.append(f"<tr{cls}>{cells}</tr>")
        return "\n".join(parts)

    return (
        """<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Docket | Paired comparisons</title>
<style>
*{box-sizing:border-box}body{margin:0 auto;max-width:1080px;padding:36px 24px 60px;
color:#193447;background:white;font:16px/1.5 system-ui,Arial,sans-serif}h1,h2{line-height:1.18}
header{border-top:4px solid #007070;padding-top:16px}
small{color:#007070;font-weight:650;letter-spacing:.08em}h1{font-size:2.15rem}
h2{font-size:1.4rem;margin-top:2.1em}p{max-width:88ch}a{color:#006666}
div{overflow-x:auto}svg{width:100%;min-width:640px;display:block;max-width:900px;margin:auto}
table{border-collapse:collapse;width:100%;font-size:.94rem;font-variant-numeric:tabular-nums}
th,td{padding:.48em .56em;text-align:right;white-space:nowrap}td{border-top:1px solid #d8e3e6}
thead{color:white;background:#193447}thead th:first-child,td:first-child{text-align:left}
th[colspan]{text-align:center;border-left:1px solid white}tr.split td{border-top:2px solid #007070}
tbody tr:hover{background:#e8f4f2}nav{display:flex;gap:22px;flex-wrap:wrap}
@media print{body{padding:0;font-size:12px}section{break-inside:avoid}nav{display:none}
thead{background:white;color:black}th,td{padding:3pt}svg{max-height:75vh;min-width:0}}
</style>
<header><small>DOCKET &nbsp; / &nbsp; OFFLINE REPRODUCTION</small>
<h1>Block opportunities and request delay</h1>
<nav><a href="#vi">Table VI</a><a href="#s1">Figure S1</a><a href="#s13">Table S13</a>
<a href="sensitivity.json">Full counts</a><a href="Docket_Figures.tex">All five figures (TeX)</a></nav></header>
<section id="vi"><h2>Table VI &nbsp; Blocks created by the favored member</h2>
<p>Each run contributes 32 seconds, including empty blocks. A win requires more blocks
under Work. The last column is the median of within-pair differences in p99.
Positive values mean longer delays under Work. The last two rows use a separate deployment.</p>
<div><table><thead><tr><th>Baseline</th><th>Offer/s</th><th>Pairs</th><th>Work</th>
<th>Base</th><th>Wins</th><th>Δp99 (ms)</th></tr></thead><tbody>"""
        + body(vi, (5, 8))
        + """
</tbody></table></div><p><a href="table_VI.csv">CSV with microseconds</a> ·
<a href="table_VI.tex">LaTeX</a></p></section>
<section id="s1"><h2>Figure S1 &nbsp; Work minus RR on the same engine</h2>
<p>The two panels share group numbers with Table S13. Symbols identify the first policy run.</p>
<div>"""
        + figure
        + """</div>
<p><a href="figure_S1.svg">SVG preview</a> · <a href="figure_S1.tex">Original TikZ format</a></p></section>
<section id="s13"><h2>Table S13 &nbsp; Individual high-load pairs</h2>
<p>Reads count requests first observed by 32 seconds. Miss counts scheduled requests
outside their two-second deadline, including unsent requests. Blocks gives the
beneficiary's count over all blocks. Differences use unrounded p99 values in each pair.
Per-run p99 is shown in whole milliseconds.</p>
<div><table><thead><tr><th colspan="3">Pair</th><th colspan="4">RR</th><th colspan="4">Work</th>
<th colspan="2">Work − RR</th></tr>
<tr><th>Offer/s</th><th>Group</th><th>First</th><th>Reads</th><th>p99</th><th>Miss</th><th>Blocks</th>
<th>Reads</th><th>p99</th><th>Miss</th><th>Blocks</th><th>p99</th><th>Created</th></tr>
</thead><tbody>"""
        + body(s13, (8,))
        + """</tbody></table></div>
<p><a href="table_S13.csv">CSV with microseconds</a> · <a href="table_S13.tex">LaTeX</a></p></section>
</html>
"""
    )


def tex_document():
    return r"""\documentclass[10pt,a4paper]{article}
\usepackage[margin=18mm]{geometry}
\usepackage{booktabs,tikz}
\pagestyle{empty}
\setlength{\parindent}{0pt}
\begin{document}
{\Large\bfseries Docket\quad Paired regional comparisons}\par\medskip
{\large\bfseries Table VI\quad Blocks by the favored member}\par
Counts include empty blocks in each 32 s window. Wins require strictly more blocks under Work.
The final column gives the median within-pair change in request p99 in milliseconds.
The last two rows are separate from the primary deployment.
\begin{center}\setlength{\tabcolsep}{6pt}\input{table_VI.tex}\end{center}
\bigskip
{\large\bfseries Figure S1\quad Work minus RR on the same engine}\par
Each row is a matched pair in Table S13. Symbols indicate which policy ran first.
Positive delay differences mean higher p99 under Work.
\begin{center}\input{fig/rr-style.tex}\end{center}
\newpage
{\large\bfseries Table S13\quad The 16 additional high-load pairs}\par\medskip
Each row compares two 32 s runs. Reads are counted during injection.
Per-run p99 uses dispatch to first read, including follow-up.
Miss counts requests outside two seconds from schedule, including unsent requests.
Blocks gives the beneficiary's count over all blocks.
\begin{center}\footnotesize\setlength{\tabcolsep}{3.5pt}\renewcommand{\arraystretch}{1.25}
\input{table_S13.tex}\end{center}
Differences use unrounded values. Request delays are in milliseconds.
The CSV files use microseconds and separate the two block counts.
\end{document}
"""
