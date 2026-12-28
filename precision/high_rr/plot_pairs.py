"""Rebuild Fig. S1 from the public run-level and paired records.

Use precision/reproduce.py for a fresh recount from the compressed captures.
This plotting-only entry point also works from the two CSV files alone.
"""

import argparse
import csv
import hashlib
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

FIGURE_DIGEST = "a5ced7313e7a9c55658ad49a75d46f02634c89b06a8ee1bdb2fbe7aa0cca1042"


def need(condition, message):
    if not condition:
        raise ValueError(message)


def points(runs, pairs):
    """Check all coordinates and symbols against both input tables."""
    source = {(int(v["rate"]), int(v["group"]), v["mode"]): v for v in runs}
    need(len(pairs) == 16 and len(source) == len(runs) == 32, "expected 16 distinct pairs")
    result = []
    for i, r in enumerate(sorted(pairs, key=lambda p: (int(p["rate"]), int(p["group"])))):
        g = i % 8 + 1
        rate = (768, 1024)[i // 8]
        need((int(r["rate"]), int(r["group"])) == (rate, g), "missing or repeated group")
        w, rr = (source[rate, g, x] for x in ("work", "rr"))
        need(
            w["batch"] == rr["batch"]
            and w["input"] == rr["input"]
            and w["status"] == rr["status"] == "ok",
            "pairing",
        )
        need(abs(int(w["index"]) - int(rr["index"])) == 1, "nonadjacent runs")
        first = int(w["index"]) < int(rr["index"])
        need(r["first"] == ("work" if first else "rr"), "policy order")
        c = int(w["created"]) - int(rr["created"])
        ms = Decimal(str(w["p99_ms"])) - Decimal(str(rr["p99_ms"]))
        need(c == int(r["created"]) and ms == Decimal(str(r["p99_ms"])), "paired deltas")
        need(-450 <= ms <= 450 and 0 <= c <= 8, "figure coordinate out of bounds")
        result.append((rate, g, first, c, ms))
    return result


def tikz(data):
    lines = [
        r"""% Source: precision/high_rr/{runs,paired}.csv. Regenerate with plot_pairs.py.
\begin{tikzpicture}[x=1mm,y=1mm, every node/.style={font=\sffamily\fontsize{8}{9.3}\selectfont,inner sep=0pt,text=inkrr}]
\definecolor{inkrr}{RGB}{29,52,70}
\definecolor{tealrr}{RGB}{0,112,112}
\definecolor{gridrr}{RGB}{204,215,219}
\definecolor{axisrr}{RGB}{100,118,127}
\newcommand{\rmark}[3]{%
\ifnum#3=1
  \fill[inkrr] (#1,#2) circle[radius=.87mm];
\else
  \draw[tealrr,fill=white,line width=.66pt] (#1,#2) ++(0,1.02) -- ++(1.02,-1.02) -- ++(-1.02,-1.02) -- ++(-1.02,1.02) -- cycle;
\fi}
\node[font=\sffamily\bfseries\footnotesize] at (17.8,9.7) {Extra blocks};
\node[font=\sffamily\bfseries\footnotesize] at (52.0,9.7) {Change in p99 (ms)};
\foreach \x/\val in {7/0,12.4/2,17.8/4,23.2/6,28.6/8,36/-400,52/0,68/+400}
  \node at (\x,4.8) {$\val$};
\foreach \rate/\dy in {768/0,{1{,}024}/-43}{
  \node[anchor=west,font=\sffamily\bfseries\footnotesize] at (0,\dy) {\rate\ requests/s};
  \draw[gridrr,line width=.45pt] (24,\dy) -- (82,\dy);
  \foreach \x in {12.4,17.8,23.2,28.6,36,44,60,68}
    \draw[gridrr,line width=.26pt] (\x,\dy-2.8) -- (\x,\dy-37);
  \foreach \x in {7,52}
    \draw[axisrr,line width=.54pt] (\x,\dy-2.8) -- (\x,\dy-37);
}
\newcommand{\rpair}[7]{%
  \node at (2,#2) {#1};
  \draw[#6,line width=.65pt] (7,#2) -- (#3,#2);
  \draw[#6,line width=.65pt] (52,#2) -- (#4,#2);
  \rmark{#3}{#2}{#5}
  \rmark{#4}{#2}{#5}
  \node[anchor=east] at (82,#2) {$#7$};
}"""
    ]
    for i, (_, g, first, c, ms) in enumerate(data):
        y = -5 - (g - 1) * 4.25 - 43 * (i // 8)
        first_style = "inkrr" if first else "tealrr"
        xleft = 7 + 2.7 * c
        xright = 52 + ms * Decimal(".04")
        signed = format(ms.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP), "+.1f")
        lines.append(
            r"\rpair"
            + "".join(
                "{" + str(s) + "}"
                for s in (
                    g,
                    f"{y:.2f}",
                    f"{xleft:.2f}",
                    f"{xright:.5f}",
                    int(first),
                    first_style,
                    signed,
                )
            )
        )
    lines.append(r"""\rmark{19}{-85.5}{1}
\node[anchor=west] at (21.2,-85.5) {Work first};
\rmark{46}{-85.5}{0}
\node[anchor=west] at (48.2,-85.5) {RR first};
\end{tikzpicture}""")
    return "\n".join(lines) + "\n"


def build(folder):
    def records(filename):
        with (folder / filename).open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))

    return tikz(points(records("runs.csv"), records("paired.csv")))


def verify(source):
    need(hashlib.sha256(source.encode("utf-8")).hexdigest() == FIGURE_DIGEST, "Fig. S1 source")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, help="new TikZ file to write")
    opt = parser.parse_args()
    result = build(Path(__file__).resolve().parent)
    verify(result)
    if opt.out:
        with opt.out.open("xb") as stream:
            stream.write(result.encode("utf-8"))
    print("Fig. S1 matches all 16 pairs, run order and p99 signs.")


if __name__ == "__main__":
    main()
