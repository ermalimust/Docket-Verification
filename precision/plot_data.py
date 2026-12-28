"""Draw Figs. 2-4 using the released, independently recounted CSV tables.

Each builder returns the editable TikZ and the corresponding numerical series.
Use plots.py to check the data, assemble all five figures and optionally typeset.
"""

import csv
import hashlib
import statistics
from collections import defaultdict

RATES = (128, 256, 512, 768, 1024)
EXPECTED = {
    "attempts": "6c9e64855ed3dd48a6962725aa8f52784fe4815185b487ee44f94a84422d5628",
    "windows": "4ef7b95cd99e30b939997da4a8549a319745c9a2fb7707e66c9fefb60d125005",
}


def read(folder, key):
    path = folder / (key + ".csv")
    if hashlib.sha256(path.read_bytes()).hexdigest() != EXPECTED[key]:
        raise ValueError("Unexpected input table: " + key)
    with path.open(encoding="utf8", newline="") as stream:
        return list(csv.DictReader(stream))


def num(v):
    return f"{v:.6f}".rstrip("0").rstrip(".")


def frame(figure, height):
    return [
        f"% Fig. {figure}. Data from Docket-Verification, precision/tables.",
        r"\begingroup",
        r"\input{fig/graphstyle.tex}%",
        r"\begin{tikzpicture}[Dplot]",
        "  " + r"\path[use as bounding box] (0,0) rectangle (252," + height + ");",
    ]


def finish(lines):
    return "\n".join(lines + [r"\end{tikzpicture}%", r"\endgroup%", ""])


def capacity(data):
    """Within (rate,suite,group) compare completed Stock and Work runs."""
    paired = defaultdict(dict)
    for d in data:
        if d["suite"] not in ("curve", "curveplus", "compare"):
            continue
        if d["arm"] not in ("work", "stock", "stock" + d["rate"], "work" + d["rate"]):
            continue
        key = (int(d["rate"]), d["suite"], int(d["group"]))
        if d["variant"] in paired[key] or not int(d["completed"]):
            raise ValueError(key)
        paired[key][d["variant"]] = d
    if len(paired) != 12:
        raise ValueError("expected twelve matched pairs")
    entries = []
    tex = frame(2, "162.62857")
    tex.append(r"""  \node[Dtitle] at (85,154.7) {(a) Rate decrease (\%)};
  \node[Dtitle] at (198,154.7) {(b) p99 delay (s)};
  % Axis ranges [-1.2,2.8] and [0.4,1.8].
  \foreach \val in {-1,0,1,2}{
    \pgfmathsetmacro{\xx}{37.5+23.75*(\val+1.2)}
    \ifnum\val=0\relax\draw[Dref] (\xx,35) -- (\xx,143);
    \else\draw[Dguide] (\xx,35) -- (\xx,143);\fi
    \Dxtick{\xx}{35}{143}{\val}
  }
  \foreach \val in {0.5,0.8,1.1,1.4,1.7}{
    \pgfmathsetmacro{\xx}{150+96*(\val-.4)/1.4}
    \draw[Dguide] (\xx,35) -- (\xx,143);
    \Dxtick{\xx}{35}{143}{\val}
  }
  \foreach \y in {56.6,78.2,99.8,121.4}{
    \draw[Dguide] (37.5,\y) -- (132.5,\y) (150,\y) -- (246,\y);
  }
  \Dframe{37.5}{35}{132.5}{143}
  \Dframe{150}{35}{246}{143}
  % Row centre, decrease (%), Stock p99 (s), Work p99 (s).
  \newcommand{\Dpair}[4]{%
    \pgfmathsetmacro{\dd}{37.5+23.75*(#2+1.2)}
    \pgfmathsetmacro{\xs}{150+96*(#3-.4)/1.4}
    \pgfmathsetmacro{\xw}{150+96*(#4-.4)/1.4}
    % Only separate a near-coincident pair vertically, keeping both x values.
    \pgfmathsetmacro{\sepY}{abs(\xw-\xs)<3.4 ? 2.32 : 0}
    \Ddia{\dd}{#1}{Dsea}
    \draw[Dlink,line width=.77pt] (\xs,#1+\sepY) -- (\xw,#1-\sepY);
    \Dstock{\xs}{#1+\sepY}
    \Dwork{\xw}{#1-\sepY}
  }""")
    for i, rate in enumerate(RATES):
        pairs = [(k, t) for k, t in sorted(paired.items()) if k[0] == rate]
        centre = 143 - 21.6 * (i + 0.5)
        if len(pairs) != (4 if rate == 512 else 2):
            raise ValueError(rate)
        tex.append(
            "  " + r"\node[anchor=east] at (32," + num(centre) + ") {" + format(rate, ",") + "/s};"
        )
        for (key, both), dy in zip(
            pairs, ([3.95, -3.95] if len(pairs) == 2 else [7.65, 2.55, -2.55, -7.65])
        ):
            stock, work = both["P"], both["T"]
            dec = 100 * (1 - int(work["seen_in"]) / int(stock["seen_in"]))
            t0, t1 = (float(x["lag_ms_99"]) / 1000 for x in [stock, work])
            if not (-1.2 < dec < 2.8 and 0.4 < t0 < 1.8 and 0.4 < t1 < 1.8):
                raise ValueError(key)
            tex.append(
                "  " + r"\Dpair" + "".join("{" + num(x) + "}" for x in [centre + dy, dec, t0, t1])
            )
            entries.append([key, dec, t0, t1])
    tex.append(r"""  \Ddia{38}{8.5}{Dsea}
  \node[anchor=west] at (44,8.5) {Paired decrease};
  \Dstock{132.7}{8.5}
  \node[anchor=west] at (138.7,8.5) {Stock};
  \Dwork{182}{8.5}
  \node[anchor=west] at (188,8.5) {Work};""")
    return finish(tex), entries


def recovery(data):
    """Show six runs per condition and the medians of their two outcomes."""
    arms = [
        ("clean", "No hold"),
        ("single", "Single"),
        ("held", "Quorum hold"),
        ("joint", "Quorum stop"),
        ("split", "Split hold"),
        ("conflict", "Split stop"),
    ]
    trials = [d for d in data if d["suite"] == "loaded" and int(d["completed"])]
    if len(trials) != 36:
        raise ValueError("expected 36 completed networks")
    tex = frame(4, "177.11208")
    tex.append(r"""  \node[Dtitle] at (105,168.5) {(a) p99 delay (s)};
  \node[Dtitle] at (205.5,168.5) {(b) Within 2 s (\%)};
  % Axis ranges [-0.8,20.8] and [35,103.5].
  \foreach \val in {0,5,10,15,20}{
    \pgfmathsetmacro{\xx}{62+86*(\val+.8)/21.6}
    \draw[Dguide] (\xx,16.2) -- (\xx,159.4);
    \Dxtick{\xx}{16.2}{159.4}{\val}
  }
  \foreach \val in {40,60,80,100}{
    \pgfmathsetmacro{\xx}{163+85*(\val-35)/68.5}
    \draw[Dguide] (\xx,16.2) -- (\xx,159.4);
    \Dxtick{\xx}{16.2}{159.4}{\val}
  }
  \foreach \y in {64.7,110.9}{
    \draw[Dguide] (62,\y) -- (148,\y) (163,\y) -- (248,\y);
  }
  \Dframe{62}{16.2}{148}{159.4}
  \Dframe{163}{16.2}{248}{159.4}
  % Six networks in fixture order. Diamonds mark the within-row medians.
  % Arguments: y, label, stroke, fill, {p99 (s)/within 2 s (%),...}, medians.
  \newcommand{\Dtrial}[7]{%
    \node[anchor=east] at (56.5,#1) {#2};
    \foreach \lag/\pct [count=\g] in {#5}{
      \pgfmathsetmacro{\yy}{#1+(\g<4 ? 12-2.65*\g : 6.55-2.65*\g)}
      \draw[#3,fill=#4,line width=.47pt]
        ({62+86*(\lag+.8)/21.6},\yy) circle[radius=.96pt]
        ({163+85*(\pct-35)/68.5},\yy) circle[radius=.96pt];
    }
    \Ddia{{62+86*(#6+.8)/21.6}}{#1}{#3}
    \Ddia{{163+85*(#7-35)/68.5}}{#1}{#3}
  }""")
    vals = []
    for index, (name, label) in enumerate(arms):
        match = sorted([q for q in trials if q["arm"] == name], key=lambda q: int(q["group"]))
        if [int(d["group"]) for d in match] != list(range(1, 7)):
            raise ValueError(name)
        dots = [(float(q["lag_ms_99"]) / 1000, float(q["by_2s_pct"])) for q in match]
        if any(not (0 < x < 20.8 and 35 < y <= 100) for x, y in dots):
            raise ValueError(name)
        mid = [statistics.median(v) for v in zip(*dots)]
        color, fill = ("Dorange", "Dorange") if index % 2 else ("Dblue", "white")
        args = [
            num(157.1 - 23.1 * (index + 0.5)),
            label,
            color,
            fill,
            ",".join(num(x) + "/" + num(y) for x, y in dots),
            *(num(x) for x in mid),
        ]
        tex.append("  " + r"\Dtrial" + "".join("{" + v + "}" for v in args))
        vals.append([name, dots, mid])
    return finish(tex), vals


def load(windows):
    """Summarize each 12 s bin by the minimum, median and maximum over runs."""
    wins = [v for v in windows if v["suite"] in ("steady", "overload") and int(v["completed"])]
    if set(int(w["rate"]) for w in wins) != set(RATES):
        raise ValueError("expected five rates")
    tex = frame(3, "173.49121")
    tex.append(r"""  \node[Dtitle] at (69,165.3) {(a) Unseen (s of input)};
  \node[Dtitle] at (198,165.3) {(b) p50 delay (s)};
  % Both panels: x = elapsed seconds, y = 0.4 to 1.22 seconds.
  \foreach \xx in {21,150}{
    \begin{scope}[shift={(\xx,0)}]
      \foreach \val in {0.4,0.6,0.8,1.0,1.2}{
        \pgfmathsetmacro{\yy}{44+135*(\val-.4)}
        \draw[Dguide] (0,\yy) -- (96,\yy);
        \draw[Dtickline] (0,\yy) -- ++(2.45,0) (96,\yy) -- ++(-2.45,0);
        \node[Dtick,anchor=east] at (-3,\yy) {$\val$};
      }
      \foreach \val in {0,24,48,72,96}{\Dxtick{\val}{44}{154.7}{\val}}
      \draw[draw=black!75,dash pattern=on .8pt off 1.3pt,line width=.54pt] (24,44) -- (24,154.7);
      \Dframe{0}{44}{96}{154.7}
      \node at (48,24.3) {Time (s)};
    \end{scope}
  }
  % Use a different symbol and line pattern for each offered rate.
  \tikzset{
    series1/.style={draw=Dblue,solid},
    series2/.style={draw=Dsea,dash pattern=on 3pt off 1.8pt},
    series3/.style={draw=Dorange,dash pattern=on 4.8pt off 1.3pt on .85pt off 1.3pt},
    series4/.style={draw=Dplum,dash pattern=on 1.55pt off 1.5pt},
    series5/.style={draw=Docre,dash pattern=on 4.45pt off 1.4pt on 1.65pt off 1.4pt}
  }
  \newcommand{\Ddatum}[3]{%
    \ifcase#1\relax\or
      \draw[Dblue,fill=white,line width=.71pt] (#2,#3) circle[radius=1.64pt];
    \or
      \fill[Dsea] (#2,#3) ++(-1.17,-1.17) rectangle ++(2.34,2.34);
    \or
      \draw[Dorange,line width=.74pt]
        (#2,#3) ++(0,1.94) -- ++(1.76,-3.19) -- ++(-3.52,0) -- cycle;
    \or
      \Ddia{#2}{#3}{Dplum}
    \or
      \draw[Docre,fill=white,line width=.76pt]
        (#2,#3) ++(0,-1.97) -- ++(1.81,3.21) -- ++(-3.62,0) -- cycle;
    \fi}
  \newcommand{\Dseries}[5]{%
    % Panel origin, style index, colour, and t/min/median/max for eight bins.
    \begin{scope}[shift={(#1,0)}]
      \ifnum#5=1\relax\foreach \t/\lo/\md/\hi [count=\i] in {#4}{
        \pgfmathsetmacro{\bottomY}{44+135*(\lo-.4)}
        \pgfmathsetmacro{\topY}{44+135*(\hi-.4)}
        \draw[#3,line width=.56pt]
          (\t,\bottomY) -- (\t,\topY)
          (\t-1.32,\bottomY) -- ++(2.64,0)
          (\t-1.32,\topY) -- ++(2.64,0);
        \coordinate (M#1-#2-\i) at (\t,{44+135*(\md-.4)});
      }
      \fi\ifnum#5=2\relax\draw[series#2,line width=.87pt]
        (M#1-#2-1)--(M#1-#2-2)--(M#1-#2-3)--(M#1-#2-4)--(M#1-#2-5)--(M#1-#2-6)--(M#1-#2-7)--(M#1-#2-8);
      \fi\ifnum#5=3\relax\foreach \t/\lo/\md/\hi in {#4}{
        \Ddatum{#2}{\t}{{44+135*(\md-.4)}}
      }
    \fi\end{scope}}
  \newcommand{\Dkey}[3]{%
    \draw[series#2,line width=.87pt] (#1-7.2,7) -- (#1+7.2,7);
    \ifnum#2=3\relax\fill[white] (#1,7) circle[radius=1.28pt];\fi
    \Ddatum{#2}{#1}{7}
    \node[Dlegend,anchor=west] at (#1+9.6,7) {#3/s};}
  \Dkey{13}{1}{128}
  \Dkey{60}{2}{256}
  \Dkey{107}{3}{512}
  \Dkey{154}{4}{768}
  \Dkey{201}{5}{1,024}""")
    vals = []
    tex.append(r"  % Whiskers first, then connecting lines, then markers.")
    tex.append(r"  \foreach \layerIndex in {1,2,3}{")
    for col, key in enumerate(("pending_mean", "p50")):
        for i, rate in enumerate(RATES):
            c = ("Dblue", "Dsea", "Dorange", "Dplum", "Docre")[i]
            data = []
            for t in range(0, 96, 12):
                y = [
                    float(k[key]) / (rate if not col else 1000)
                    for k in wins
                    if float(k["start"]) == t and int(k["rate"]) == rate
                ]
                if len(y) != (3 if rate <= 512 else 2) or min(y) < 0.4 or max(y) > 1.22:
                    raise ValueError((t, rate))
                data.append([t + 6, min(y), statistics.median(y), max(y)])
            vals.append([key, rate, data])
            tex.append("  % " + str(rate) + " requests/s, " + key)
            tex.append(
                "  "
                + r"\Dseries{"
                + str(21 if not col else 150)
                + "}{"
                + str(i + 1)
                + "}{"
                + c
                + "}{%"
            )
            tex.append(
                "    "
                + ",%\n    ".join("/".join(num(v) for v in point) for point in data)
                + r"}{\layerIndex}"
            )
    tex.append("  }")
    return finish(tex), vals
