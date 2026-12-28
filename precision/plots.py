"""Recreate the five print figures from the released diagram and four CSV files.

From the repository root use python -B precision/plots.py --out figures --pdf.
Without --pdf this exports editable TeX only. Without --out it verifies in memory.
"""

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import plot_data
from high_rr import plot_pairs

ROOT = Path(__file__).resolve().parent
FIGURES = {
    "Fig1": "example",
    "Fig2": "capacity",
    "Fig3": "load",
    "Fig4": "recovery",
    "FigS1": "rr-style",
}
STEMS = (*FIGURES, "Docket_Figures")
# SHA-256 of the seven TeX inputs in the paper and of the overview.
# Compare after generation. Coordinates and statistics come from the CSVs.
PRINT = {
    "fig/example.tex": "a1b3d25035347f319b1c2796c7aa5c466fe77f3b9e1b094e5825f44ba6a3f0af",
    "fig/graphstyle.tex": "869e50727bd6843b148840f5b52849be5851acd59ed9cabdbdc60144c1736c7a",
    "fig/capacity.tex": "35e07d270e9890ce6bb496117f2b83d943c5ce89ce57f6ca85649d9f21fe88bc",
    "fig/load.tex": "1a9b28f03a195e75b39a7f686c64edd7b1e8f06574bf9f2c39bc259a864e52c2",
    "fig/recovery.tex": "e1dfa09c0c47507ea3188b2765ba72aa77ec99246c871d24e1b54052194ace2f",
    "fig/rrpairs.tex": "a5ced7313e7a9c55658ad49a75d46f02634c89b06a8ee1bdb2fbe7aa0cca1042",
    "fig/rr-style.tex": "8c12bf01c08631cbe6f668a97eabed5eabfc46a63f9624a76372c4bd9979bf08",
    "Docket_Figures.tex": "2e581996e3eb2e604abcf47d20de868e9e11343a34d3b6ae9df824fedb216702",
}
RR_INPUTS = {
    "runs.csv": "4e274ff164d7d526b8d3c3025cb8fd5d810f16a22d651615c8a24c9500f55d5a",
    "paired.csv": "fa74a3c8be84cc37a99efb473173435dc1caf92ee3ae0c7f66ee50103f34f6d9",
}

DRIVER = r"""\documentclass[border=4pt]{standalone}
\usepackage{amsmath,amssymb,xcolor,tikz}
\usetikzlibrary{arrows.meta,positioning,calc,fit,backgrounds}
\pdfinfoomitdate=1
\pdftrailerid{}
\begin{document}%
\input{fig/NAME.tex}%
\end{document}
"""


def check_digest(data, expected, name):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("Digest mismatch for " + name)


def example():
    """Check the schematic's settlement example separately from the empirical data."""
    diagram = (ROOT / "tikz/example.tex").read_bytes()
    b, c, rho = 1, 3, 16
    credits = (8, 0, 0, 0)
    initial = [rho * b] * len(credits)
    settled = [rho * b + rho * c * u // max(c, sum(credits)) for u in credits]
    before = ",".join(map(str, initial))
    after = r"\mathbf{" + str(settled[0]) + "}," + ",".join(map(str, settled[1:]))
    for item in [r"Eight units for $v_1$", rf"b={b},\ c={c},\ \rho={rho}", before, after]:
        if item.encode() not in diagram:
            raise ValueError("Fig. 1 does not match the settlement example")
    if diagram.count(b"$(1,1,1,1)$") != 2:
        raise ValueError("Fig. 1 voting powers must be unchanged")
    return diagram


def sources():
    """Return the checked print sources, the five drivers and the one-page layout."""
    attempts = plot_data.read(ROOT / "tables", "attempts")
    windows = plot_data.read(ROOT / "tables", "windows")
    rr = ROOT / "high_rr"
    for name, digest in RR_INPUTS.items():
        check_digest((rr / name).read_bytes(), digest, name)
    pairs = plot_pairs.build(rr)
    plot_pairs.verify(pairs)
    files = {
        "fig/example.tex": example(),
        "fig/graphstyle.tex": (ROOT / "tikz/graphstyle.tex").read_bytes(),
        "fig/capacity.tex": plot_data.capacity(attempts)[0].encode(),
        "fig/load.tex": plot_data.load(windows)[0].encode(),
        "fig/recovery.tex": plot_data.recovery(attempts)[0].encode(),
        "fig/rrpairs.tex": pairs.encode(),
        "fig/rr-style.tex": (ROOT / "tikz/rr-style.tex").read_bytes(),
        "Docket_Figures.tex": (ROOT / "tikz/Docket_Figures.tex").read_bytes(),
    }
    if files.keys() != PRINT.keys():
        raise ValueError("Unexpected print inputs")
    for name, data in files.items():
        check_digest(data, PRINT[name], name)
    for stem, name in FIGURES.items():
        files[stem + ".tex"] = DRIVER.replace("NAME", name).encode()
    return files


def save(folder, files):
    folder.mkdir(parents=True, exist_ok=False)
    for name, data in files.items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(data)


def compile_pdfs(files, stems=STEMS):
    """Compile with shell escape disabled, without exporting logs or auxiliary files."""
    engine = shutil.which("pdflatex")
    if not engine:
        raise RuntimeError("pdfLaTeX is required for --pdf.")
    with tempfile.TemporaryDirectory(prefix="docket-tex-") as tmp:
        work = Path(tmp) / "print"
        save(work, {name: data for name, data in files.items() if name.endswith(".tex")})
        pdfs = {}
        for stem in stems:
            job = subprocess.run(
                [
                    engine,
                    "-no-shell-escape",
                    "-halt-on-error",
                    "-file-line-error",
                    "-interaction=nonstopmode",
                    stem + ".tex",
                ],
                cwd=work,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
            )
            log = job.stdout.decode("utf8", "replace")
            transcript = work / (stem + ".log")
            if transcript.is_file():
                log = transcript.read_text(encoding="utf8", errors="replace")
            errors = [
                line
                for line in log.splitlines()
                if any(
                    word in line
                    for word in ("Overfull", "Missing character:", "LaTeX Font Warning:")
                )
            ]
            if job.returncode or errors:
                raise RuntimeError(
                    "Check pdfLaTeX dependencies for "
                    + stem
                    + ".tex\n"
                    + "\n".join(errors[:5])
                    + "\n"
                    + log[-1800:]
                )
            pdfs[stem + ".pdf"] = (work / (stem + ".pdf")).read_bytes()
        return pdfs


def options(parser):
    parser.add_argument("--out", type=Path, help="new directory outside precision/")
    parser.add_argument("--pdf", action="store_true", help="also typeset vector PDFs with pdfLaTeX")
    args = parser.parse_args()
    if sys.version_info < (3, 11) or sys.flags.optimize:
        parser.error("Use Python 3.11 or newer without -O.")
    if args.out:
        if args.out.is_symlink():
            parser.error("Choose a new directory, not a symbolic link.")
        args.out = args.out.resolve()
        if args.out.exists() or args.out.is_relative_to(ROOT):
            parser.error("Choose a new directory outside precision/. No files will be overwritten.")
    if args.pdf and (not args.out or not shutil.which("pdflatex")):
        parser.error("--pdf needs --out and pdfLaTeX on PATH.")
    return args


def export(args, files, stems=STEMS):
    print(
        "Matched Figs. 1-4 and S1: one example, 12 pairs, 80 window summaries, "
        "36 recovery runs and 16 additional pairs."
    )
    if args.out:
        if args.pdf:
            files.update(compile_pdfs(files, stems))
        save(args.out, files)
        print(
            "Five figures:", args.out / ("Docket_Figures.pdf" if args.pdf else "Docket_Figures.tex")
        )


def main():
    args = options(argparse.ArgumentParser(description=__doc__))
    export(args, sources())


if __name__ == "__main__":
    main()
