"""Import v1.0.0 modules only after checking the pinned source subset."""

import importlib
import sys

from build import ROOT, sources

sources()
sys.path.insert(0, str(ROOT / "code/recovery3"))
sys.path.insert(0, str(ROOT / "code/final"))
audit = importlib.import_module("audit")
bench = importlib.import_module("bench")
evaluate = importlib.import_module("evaluate")
postread = importlib.import_module("postread")
replay = importlib.import_module("replay")
rolling = importlib.import_module("rolling")
extended = importlib.import_module("extended")
cohort = importlib.import_module("cohort")
gates = importlib.import_module("run").gates
