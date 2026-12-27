"""Offline verification. No SSH or cloud account required. Input is never rewritten."""

import argparse
import csv
import gzip
import io
import json
import subprocess
from pathlib import Path

from agent import LC, VM, b64
from build import ROOT, TARGETS, check, exe, platform_id, read, sha, sources, validate
from design import drivers, label, lines, order
from fleet import REGIONS, ROLES, program_files
from pinned import audit, evaluate, replay
from receipts import check_transport


def check_stage(doc, deployment):
    check(doc["drivers"] == drivers(), "capture code fingerprint")
    check(doc["roles"] == list(ROLES) and deployment["mode"] == doc["mode"], "mode")
    check(
        doc["validators"] == 4
        and doc["q"] == 3
        and doc["slots"] == 32
        and doc["warm_height"] == 6
        and doc["follow_seconds"] == 25
        and doc["gomaxprocs"] == 2,
        "limits",
    )
    check(doc["mode"] in ("loopback", "five-host-ssh", "isolated-linux-ssh"), "profile")
    check(doc["version"] == 1 and doc["controller"] in TARGETS, "version or controller")
    check(
        doc["target"] == (doc["controller"] if doc["mode"] == "loopback" else "linux-amd64"),
        "target / mode mismatch",
    )
    check(
        doc["requested_regions"] == (list(REGIONS) if doc["mode"] == "five-host-ssh" else None),
        "requested region labels",
    )
    check(set(doc["binaries"]) == {doc["target"], doc["controller"]}, "binary platforms")
    fixed = read(ROOT / "expected.json")
    bridges = read(ROOT / "relay/checksums.json")
    pins = sources()
    for system, record in doc["binaries"].items():
        check(
            record["platform"] == system
            and record["files"] == {**fixed[system], "bridge": bridges[system]}
            and record["source"] == pins,
            "build identity",
        )
    if doc["mode"] == "isolated-linux-ssh":
        check(
            doc["emulated_egress_ms"]
            == {"delay": [1, 1, 14, 23, 1], "flat": [0] * 5}[doc["lab_profile"]]
            and not doc["requested_regions"],
            "local lab labels",
        )
    else:
        check(doc["lab_profile"] is None and doc["emulated_egress_ms"] is None, "lab flag")
    roles = deployment["hosts"]
    check(
        [x["role"] for x in roles] == list(range(5)) and len({x["leaf"] for x in roles}) == 5,
        "agent membership",
    )
    check(
        all(str(r["platform"]).lower() + "-amd64" == doc["target"] for r in roles),
        "agent operating system",
    )
    if doc["mode"] == "five-host-ssh":
        check(len({x["host"] for x in roles}) == 5, "machine identities")
    b = doc["binaries"][doc["target"]]
    programs = program_files()
    staged = deployment["staged"]
    check(set(staged) == set(VM + LC), "role inventory")
    for name, row in staged.items():
        check(row["roles"] == [i for i in range(5) if name in (VM if i < 4 else LC)], "wrong recipient")
        check(
            row["sha256"] == (sha(programs[name]) if name in programs else b["files"][name]),
            "transfer checksum",
        )


def exported(path, h):
    check(sha(path) == h, "changed " + path.name)
    return json.loads(gzip.decompress(path.read_bytes()))


def csv_bytes(rows):
    s = io.StringIO()
    w = csv.DictWriter(
        s, fieldnames=list(dict.fromkeys(k for r in rows for k in r)), lineterminator="\n"
    )
    w.writeheader()
    w.writerows(rows)
    return s.getvalue().encode()


def emit(p, data, write):
    if write:
        with p.open("xb") as f:
            f.write(data)
    else:
        check(p.read_bytes() == data, "stale file " + p.name)


def audit_folder(root, cache, write=False):
    host = platform_id()
    local = cache / host
    validate(cache, host)
    doc = read(root / "plan.json")
    check_stage(doc, read(root / "deployment.json"))
    # lab.json is appended by the outer supervisor after the controller exits.
    # The capture-time audit runs before that point.
    if (root / "lab.json").is_file():
        lab = read(root / "lab.json")
        if "adapter_sha256" in lab:
            check(
                doc["controller"] == "windows-amd64"
                and lab["adapter_sha256"] == sha(ROOT / "lab/windows.py"),
                "Windows lab adapter",
            )
        check(
            doc["mode"] == lab["environment"] == "isolated-linux-ssh"
            and doc["lab_profile"] == lab["profile"]
            and doc["suite"] == lab["suite"]
            and lab["exit"] == 0
            and lab["network_namespaces"] == lab["ssh_hosts"] == 5
            and doc["emulated_egress_ms"] == lab["egress_ms"],
            "lab envelope",
        )
    elif not write:
        check(doc["mode"] != "isolated-linux-ssh", "missing lab envelope")
    if (cache / doc["target"] / "build.json").exists():
        check(
            validate(cache, doc["target"])["files"] == doc["binaries"][doc["target"]]["files"],
            "run binary pin",
        )
    else:
        check(host != doc["target"], "cache missing")
    series = root / "records"
    transport = root / "transport"
    cells = order(doc["suite"])
    timed = "arm" in cells[0]
    check(
        doc["order"] == cells
        and doc["measurements"] == timed
        and doc["commit_ms"] == (100 if timed else 230),
        "study order",
    )
    rows = lines(series / "runs.ndjson")
    started = lines(root / "started.ndjson")
    check(len(cells) == len(rows) == len(started), "incomplete schedule")
    paths = {label(c) for c in cells}
    check(set(x.name for x in transport.glob("*.json.gz")) == paths, "trace coverage")
    if timed:
        paths |= {f"input-{c['rep']}.json.gz" for c in cells}
    check(set(x.name for x in series.glob("*.json.gz")) == paths, "record coverage")
    table = []
    blocks = signatures = transactions = 0
    previous = None
    prior_end = None
    groups = set()
    if not timed:
        native = [
            json.loads(line)
            for line in subprocess.check_output([exe(local, "audit"), series], timeout=600).splitlines()
        ]
        nby = {v["file"]: v for v in native}
        check(set(nby) == paths and len(native) == len(paths), "native audit coverage")
    for j, (cell, entry, before) in enumerate(zip(cells, rows, started, strict=True), 1):
        name = cell["arm"] if timed else cell["case"]
        f = entry["file"]
        rep = cell["rep"]
        check(
            before
            == dict(
                index=j,
                **cell,
                file=label(cell),
                start=entry["start"],
                **({"fixture": entry["fixture"]} if timed else {}),
            )
            and all(entry[k] == v for k, v in before.items())
            and entry["status"] == "ok",
            "attempt provenance",
        )
        check(
            entry["elapsed"] > 0
            and entry["start"] <= entry["end"]
            and (prior_end is None or prior_end <= entry["start"]),
            "overlapping attempts",
        )
        prior_end = entry["end"]
        raw = exported(series / f, entry["sha256"])
        wire = exported(transport / f, entry["trace"])
        if timed and rep != previous:
            previous = rep
            fixture = exported(series / f"input-{rep}.json.gz", entry["fixture"])
            check(entry["fixture"] not in groups, "independent testnets")
            groups.add(entry["fixture"])
            fixture_hash = entry["fixture"]
            inputs = [b64(z) for z in fixture["inputs"]]
            genesis = json.loads(b64(fixture["genesis"]))
        if timed:
            check(entry["fixture"] == fixture_hash, "within-repetition fixture")
            metrics = evaluate.run_metrics(raw, inputs, genesis, cell["rate"], cell["seconds"], name)
            blocks += metrics["commits"]
            transactions += metrics["observed"]
        else:
            check(
                raw["scenario"] == name
                and raw["case"]
                == {"link-outage": "one", "lag": "after-finalize", "cohort-fast": "mixed-cohort"}.get(
                    name, name
                ),
                "scenario",
            )
            metrics = audit.audit(series / f)
            check(
                metrics["heights"] == nby[f]["commits"] and metrics["votes"] == nby[f]["votes"],
                "native totals",
            )
            blocks += metrics["heights"]
            signatures += nby[f]["votes"]
            if name == "rolling":
                from rolling import schedule

                check(
                    [[x["peer"], x["delay"]] for x in raw["rolling"]] == schedule(4, rep),
                    "rotation schedule",
                )
        check(metrics == entry["stats"], "metric mismatch")
        obs = check_transport(name, raw, wire, fixture if timed else None)
        check(obs == entry["transport"], "relay mismatch")
        table.append(dict(index=j, **cell, **metrics, **obs))
    if timed:
        replay.main(series, exe(local, "blocks"), write=write)
        native = read(series / "native.json")
        check(
            native["blocks"] == blocks and read(series / "replay.json")["transactions"] == transactions,
            "native reconstruction",
        )
    else:
        emit(
            series / "native.json",
            (
                json.dumps(sorted(native, key=lambda x: x["file"]), sort_keys=True, indent=2) + "\n"
            ).encode(),
            write,
        )
    totals = dict(
        mode=doc["mode"],
        suite=doc["suite"],
        cells=len(cells),
        verified_blocks=blocks,
        proof_replies=sum(t["proof_ok"] for t in table),
        signed_replies=sum(t["signed"] for t in table),
        proof_failures=sum(t["proof_failed"] for t in table),
        rpc_failures=sum(t["rpc_failures"] for t in table),
    )
    for k in (
        "paired",
        "proof_not_ready",
        "proof_caller_closed",
        "closed_at_least_300ms",
        "closed_peer_ready",
        "proof_dial",
        "proof_peer_dial",
        "proof_timeout",
        "proof_other",
        "proof_at_least_300ms",
    ):
        totals[k] = sum(t[k] for t in table)
    totals["max_successful_proof_us"] = max(t["proof_max_us"] for t in table)
    if timed:
        totals.update(
            pre_rpc_failed=sum(t["pre_rpc_failed"] for t in table),
            sender_rpc_failed=sum(t["sender_rpc_failed"] for t in table),
            collection_rpc_failed=sum(t["collection_rpc_failed"] for t in table),
            requested=sum(t["planned"] for t in table),
            observed=transactions,
            commit_signatures=native["commit_signatures"],
            poll_errors=sum(t["queries_failed"] for t in table),
        )
    else:
        totals.update(
            votes=signatures,
            lock_resumed=sum(t["lock_resumed"] for t in table),
            interrupted=sum(t["interrupted"] for t in table),
        )
    emit(root / "verified.json", (json.dumps(totals, sort_keys=True, indent=2) + "\n").encode(), write)
    emit(root / "cells.csv", csv_bytes(table), write)
    print("VERIFIED", totals, flush=True)
    return totals


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cache", type=Path, required=True)
    p.add_argument("directory", type=Path)
    a = p.parse_args()
    audit_folder(a.directory.resolve(), a.cache.resolve())
