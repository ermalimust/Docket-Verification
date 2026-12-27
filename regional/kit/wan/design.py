"""Predeclared, ordered campaign cells. Never label emulation as WAN data."""

import json
import os

from agent import enc
from build import ROOT, check, read, sha, sources
from exercise import FAULTS
from pinned import bench

SUITES = ("preflight", "locks", "smoke", "low", "recovery", "acceptance", "long", "load-check")


def order(suite):
    if suite == "locks":
        return [dict(rep=k, case="lock-conflict") for k in range(1, 7)]
    if suite == "long":
        plan = read(ROOT / "evidence/final/long/plan.json")["order"]
        check(plan == bench.design("long") and len(plan) == 48, "pinned order")
        return [dict(rep=r, rate=rate, arm=a, seconds=s) for r, rate, a, s in plan]
    if suite in ("low", "smoke", "load-check"):
        return [
            dict(
                rep=1,
                rate={"low": 8, "smoke": 32, "load-check": 512}[suite],
                arm=a,
                seconds={"low": 8, "smoke": 4, "load-check": 24}[suite],
            )
            for a in "PADT"
        ]
    cases = {
        "preflight": ("baseline", "one"),
        "recovery": FAULTS,
        "acceptance": (
            "one",
            "no-quorum",
            "link-outage",
            "lock-conflict",
            "late",
            "mixed-cohort",
            "rolling",
        ),
    }[suite]
    return [dict(rep=1, case=x) for x in cases]


def label(cell):
    if "case" in cell:
        return f"4_{cell['case']}_{cell['rep']}.json.gz"
    return f"{cell['rep']}-{cell['rate']}-{cell['arm']}.json.gz"


def drivers():
    # Audit/report code can evolve without altering how a trace was captured.
    keys = [
        "wan/" + x + ".py"
        for x in ("build", "agent", "design", "fleet", "exercise", "topology", "pinned", "run5")
    ] + ["lab/isolated.py", "lab/test.sh"]
    return {**sources(), **{x: sha(ROOT / x) for x in keys}}


def append(path, obj):
    with path.open("ab", buffering=0) as f:
        f.write(enc(obj) + b"\n")
        os.fsync(f.fileno())


def lines(path):
    return [json.loads(x) for x in path.read_bytes().splitlines()]
