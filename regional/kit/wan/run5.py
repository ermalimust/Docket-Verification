"""Run a new five-role test in temporary directories. Local by default."""

import argparse
import contextlib
import datetime as dt
import json
import os
import tempfile
import time
from pathlib import Path

from build import ROOT, check, dump
from design import SUITES, append, drivers, label, order
from exercise import Exercise, timed
from fleet import REGIONS, ROLES, Fleet
from pinned import audit, bench, evaluate
from receipts import check_transport
from topology import Fixture


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="milliseconds")


def inputs():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True, help="verified build directory")
    p.add_argument("--output", type=Path, required=True, help="unused local directory outside sync")
    p.add_argument("--suite", choices=SUITES, default="preflight")
    p.add_argument("--inventory", type=Path, help="five roles (omit for loopback)")
    p.add_argument("--ssh-config", type=Path, help="user SSH aliases and known host file")
    p.add_argument("--lab", choices=("flat", "delay"), help=argparse.SUPPRESS)
    p.add_argument(
        "--plan-only",
        action="store_true",
        help="validate binaries and inventory without contacting hosts",
    )
    return p.parse_args()


def run(a):
    if os.name != "nt":
        os.umask(0o077)
    f = Fleet(a)
    cells = order(a.suite)
    out = a.output.resolve()
    check("onedrive" not in str(out).lower(), "write outside sync")
    check("onedrive" not in str(tempfile.gettempdir()).lower(), "choose a private temp directory")
    check(not out.exists(), "output already exists")
    check(not out.is_relative_to(ROOT) and not ROOT.is_relative_to(out), "output outside source tree")
    bench_run = "arm" in cells[0]
    doc = dict(
        version=1,
        mode=f.kind,
        emulated_egress_ms={"flat": [0] * 5, "delay": [1, 1, 14, 23, 1]}.get(f.lab),
        lab_profile=a.lab,
        roles=list(ROLES),
        requested_regions=list(REGIONS) if f.kind == "five-host-ssh" else None,
        suite=a.suite,
        order=cells,
        measurements=bench_run,
        controller=f.host,
        target=f.target,
        binaries=f.pinned,
        drivers=drivers(),
        staged_at=utc(),
        slots=32,
        warm_height=6,
        follow_seconds=25,
        commit_ms=100 if bench_run else 230,
        validators=4,
        q=3,
        gomaxprocs=2,
    )
    if a.plan_only:
        print(json.dumps(dict(mode=f.kind, suite=a.suite, cells=cells, offline=True)))
        return
    out.mkdir(parents=True)
    result = out / "records"
    result.mkdir()
    links = out / "transport"
    links.mkdir()
    dump(out / "plan.json", doc)
    print(f.kind, a.suite, len(cells), "attempts. No measured retries.", flush=True)
    with f:
        dump(out / "deployment.json", f.manifest)
        print("staged and verified on 5 roles", utc(), flush=True)
        for rep in sorted({c["rep"] for c in cells}):
            group = [(j, c) for j, c in enumerate(cells, 1) if c["rep"] == rep]
            with contextlib.ExitStack() as stack:
                if bench_run:
                    n = max(c["rate"] * c["seconds"] for j, c in group)
                    home = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="dkt-group-")))
                    fix = Fixture(f, home, n)
                    h = bench.packed(result / f"input-{rep}.json.gz", fix.public)
                    print("fixture", rep, n, h[:12], flush=True)
                for j, c in group:
                    name = c["arm"] if bench_run else c["case"]
                    entry = dict(index=j, **c, file=label(c), start=utc())
                    if bench_run:
                        entry["fixture"] = h
                    append(out / "started.ndjson", entry)
                    start = time.perf_counter()
                    print(j, c, "started", utc(), flush=True)
                    try:
                        if bench_run:
                            raw, wire = timed(fix, name, c["rate"], c["seconds"])
                        else:
                            with tempfile.TemporaryDirectory(prefix="dkt-recovery-") as tmp:
                                fix = Fixture(f, Path(tmp), 12)
                                raw, wire = Exercise(fix, name, rep).perform()
                        path = result / entry["file"]
                        entry["sha256"] = bench.packed(path, raw)
                        entry["trace"] = bench.packed(links / entry["file"], wire)
                        entry["transport"] = check_transport(
                            name, raw, wire, fix.public if bench_run else None
                        )
                        if bench_run:
                            stats = evaluate.run_metrics(
                                raw, fix.inputs, fix.g, c["rate"], c["seconds"], name
                            )
                            info = dict(
                                observed=stats["observed"],
                                by=stats["by"],
                                failed_queries=stats["queries_failed"],
                                p99_ms=stats["p99_ms"],
                            )
                        else:
                            stats = audit.audit(path)
                            info = dict(
                                creation=stats["creation"],
                                decision=stats["decision"],
                                heights=stats["heights"],
                                transfers=entry["transport"]["proof_ok"],
                            )
                        entry.update(stats=stats, status="ok")
                        print("PASS", j, name, info, flush=True)
                    except BaseException as e:
                        entry.update(status="failed", failure=type(e).__name__)
                        print("FAILED", j, name, type(e).__name__, flush=True)
                        f.show()
                        with contextlib.suppress(Exception):
                            partial = f.finish()
                            bench.packed(out / f"stopped-{j}.json.gz", partial)
                        raise
                    finally:
                        entry.update(end=utc(), elapsed=round(time.perf_counter() - start, 3))
                        append(result / "runs.ndjson", entry)
    check(drivers() == doc["drivers"], "driver changed during study")
    import verify

    verify.audit_folder(out, a.cache.resolve(), write=True)


if __name__ == "__main__":
    run(inputs())
