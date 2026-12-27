"""Verify the relay record against immutable exports and the frozen replay."""

import json
import re
from collections import Counter

from agent import b64, digest, enc
from build import check
from pinned import audit, postread


def blocks(row):
    for b in row["blocks"]:
        yield json.loads(b64(b["block"]["data"]["txs"][0]))


def proof_records(row, fixture, timed, roles):
    ids = [
        v["address"]
        for v in (json.loads(b64(fixture["genesis"]))["validators"] if timed else row["genesis"])
    ]
    cfg = fixture["rules"] if timed else row["rules"]
    keys = {v["Address"]: b64(v["Key"]) for v in cfg["Members"]}
    check(sorted(ids) == list(keys) and len(ids) == 4, "proof membership")
    known = {}
    pub = {}

    def remember(h, r, msg):
        check(known.setdefault((h, r), msg) == msg, "different bodies for a height/round")

    def cert(h, r, c):
        body = c["Body"]
        signers = [v["Signer"] for v in c["Votes"]]
        check(
            body["Base"]["Chain"] == cfg["Chain"]
            and body["Base"]["Epoch"] == audit.H("epoch", cfg)
            and body["Base"]["Height"] == h
            and body["Round"] == r
            and body["Reason"] == "precommit-wait-elapsed",
            "certificate context",
        )
        check(3 <= len(signers) <= 4 and signers == sorted(set(signers)), "certificate signers")
        msg = bytes.fromhex(audit.H("timeout", body))
        remember(h, r, msg)
        for v in c["Votes"]:
            audit.signature(keys[v["Signer"]], v["Signature"], msg)

    if not timed:
        # audit.audit independently reconstructs bases, order and timeouts.
        for packet in blocks(row):
            for r, c in enumerate(packet["Path"]):
                cert(packet["Base"]["Height"], r, c)
        for events in row["events"]:
            for e in events:
                if e["event"] == "advance":
                    for r, c in enumerate(e["data"]["proof"]["Path"]):
                        cert(e["h"], r, c)
                if e["event"] == "intent" and e["data"]["Kind"] == "timeout":
                    remember(e["h"], e["r"], b64(e["data"]["Sign"]))
    else:
        for b in row["Blocks"]:
            for r, c in enumerate(json.loads(b64(b["Path"]))["Path"]):
                cert(b["Height"], r, c)
    for j, item in enumerate(roles):
        for k, v in item["proof"].items():
            kind, a, b = k.split("-")
            h = int(a)
            r = int(b)
            check(j < 4 and kind in ("cert", "share") and h > 0 and 0 <= r < 128, "export name")
            if kind == "cert":
                cert(h, r, v)
            else:
                check(v["Signer"] == ids[j], "published role")
            pub[(j, kind, h, r)] = v
    verified = set()
    for (j, k, h, r), v in pub.items():
        if k == "share" and (h, r) in known:
            audit.signature(keys[ids[j]], v["Signature"], known[h, r])
            verified.add((j, h, r))
    return pub, verified


def resources(trace):
    pairs = trace["resources"]
    check(len(pairs) == 5, "one sample pair per role")
    systems = {v["os"] for pair in pairs for v in pair}
    check(len(systems) == 1, "mixed sampling platforms")
    result = {}
    for i, (start, end) in enumerate(pairs):
        delta = end["seconds"] - start["seconds"]
        check(delta > 0, "sample ordering")
        if start["os"] != "Linux":
            continue
        expected = {"link"} if i == 4 else {"val", "app", "link"}
        check(set(start["children"]) == set(end["children"]) == expected, "CPU coverage")
        label = "load" if i == 4 else "v" + str(i + 1)
        result[label + "_sample_s"] = round(delta, 5)
        for name in sorted(expected):
            a = start["children"][name]
            b = end["children"][name]
            d = b["cpu"] - a["cpu"]
            check(d >= 0, "child CPU went backwards")
            result[label + "_" + name + "_cores"] = round(d / delta, 4)
            result[label + "_" + name + "_rss_end_mib"] = round(
                b["rss_pages"] * b["page_size"] / 1048576, 2
            )
            u = a["write_bytes"]
            v = b["write_bytes"]
            result[label + "_" + name + "_write_bytes"] = None if u is None or v is None else v - u
        if i == 4:
            used = end["waited_cpu"] - start["waited_cpu"]
            check(used > 0, "missing sender process")
            result["sender_cores"] = round(used / delta, 4)
    return result


def exchange_audit(roles):
    """One outbound call may finish before its remote handler. A successful
    reply requires both logs to agree. Count cancellations separately and
    never label a connection error or HTTP 404 as observed packet loss."""
    incoming = {}
    outgoing = {}
    receipts = {}
    canceled = Counter()
    reasons = Counter()
    rpc = Counter()
    limits = {
        "ok": 200,
        "not_ready": 404,
        "timeout": 502,
        "upstream_status": 502,
        "oversized": 502,
        "caller_closed": 502,
        "transport": 502,
        "connect": 502,
    }
    for i, role in enumerate(roles):
        for part in role["links"]:
            routes = Counter()
            counts = Counter()
            for x in part["Exchanges"]:
                a = x["From"]
                b = x["To"]
                key = x["Request"]
                side = x["Side"]
                check(
                    re.fullmatch("[0-9a-f]{32}", key)
                    and side in ("in", "out")
                    and i == (a if side == "out" else b)
                    and 0 <= a < 4
                    and 0 <= b < 4
                    and a != b,
                    "exchange ID/role",
                )
                check(
                    x["Outcome"] in limits and x["Status"] == limits[x["Outcome"]] and x["Micros"] >= 0,
                    "exchange outcome",
                )
                check(re.fullmatch(r"/proof/[1-9][0-9]*/[0-9]+", x["Path"]), "exchange path")
                check(
                    0 <= x["Length"] <= 16384
                    and (
                        (re.fullmatch("[0-9a-f]{64}", x["Digest"]) and x["Length"] > 0)
                        if x["Status"] == 200
                        else x["Digest"] == ""
                    ),
                    "exchange length/digest",
                )
                route = f"{side}/proof/{a}/{b}"
                routes[route] += 1
                counts[route, x["Status"]] += 1
                if side == "out":
                    check(key not in outgoing, "nonunique caller ID")
                    outgoing[key] = x
                else:
                    incoming.setdefault(key, []).append(x)
            for v in part["Evidence"]:
                key = v["Request"]
                check(
                    key not in receipts and key in outgoing and outgoing[key]["Status"] == 200,
                    "unbound evidence",
                )
                check(all(v[t] == outgoing[key][t] for t in v), "outgoing receipt")
                receipts[key] = v
            checks = 0
            for k, data in part["ByRoute"].items():
                if "/proof/" in k:
                    check(
                        routes.pop(k, 0) == data["Requests"]
                        and [counts[k, status] for status in (200, 404, 502)]
                        == [data[v] for v in ("Ok", "Miss", "Failed")],
                        "per-route exchange accounting",
                    )
                else:
                    checks += data["Failed"]
            check(
                not routes and checks == sum(part["RPCFailures"].values()),
                "per-route failure accounting",
            )
            if i == 4:
                rpc.update(part["RPCFailures"])
    good = []
    for key, x in outgoing.items():
        peers = incoming.get(key, [])
        check(
            all(all(x[k] == p[k] for k in ("Path", "From", "To")) for p in peers), "proof ID misrouting"
        )
        if x["Status"] in (200, 404):
            check(
                any(all(x[k] == p[k] for k in ("Status", "Digest", "Length")) for p in peers),
                "missing matching remote reply",
            )
            if x["Status"] == 200:
                check(key in receipts, "missing signed transfer receipt")
                good.append(x["Micros"])
            continue
        cause = x["Outcome"]
        if cause == "upstream_status" and peers:
            cause = "peer_" + peers[-1]["Outcome"]
        reasons[cause] += 1
        if cause == "caller_closed":
            if x["Micros"] >= 300000:
                canceled["at_limit"] += 1
            if any(p["Status"] == 200 for p in peers):
                canceled["remote_ready"] += 1
    check(
        sum(reasons.values()) == sum(x["Status"] == 502 for x in outgoing.values()),
        "proof outcome conservation",
    )
    check(len(receipts) == len(good), "one receipt per successful reply")
    return dict(
        paired=len(good),
        proof_max_us=max(good, default=0),
        proof_at_least_300ms=sum(x >= 300000 for x in good),
        proof_caller_closed=reasons["caller_closed"],
        closed_at_least_300ms=canceled["at_limit"],
        closed_peer_ready=canceled["remote_ready"],
        proof_dial=reasons["connect"],
        proof_peer_dial=reasons["peer_connect"],
        proof_timeout=reasons["timeout"] + reasons["peer_timeout"],
        proof_other=sum(
            n
            for k, n in reasons.items()
            if k not in ("caller_closed", "connect", "peer_connect", "timeout", "peer_timeout")
        ),
        rpc_upstream_status=rpc["upstream_status"],
        rpc_connect=rpc["connect"],
        rpc_closed=rpc["caller_closed"],
    )


def timing_phases(row, trace):
    before = trace["reads"]["pre"]
    end = trace["reads"]["post"]
    last = trace["roles"][4]["links"][0]["ByMethod"]

    def count(d, m, what="Requests"):
        return d.get(m, {}).get(what, 0)

    def total(d, key):
        return sum(x[key] for x in d.values())

    for methods in (before, end, last):
        check(
            all(x["Requests"] == x["Ok"] + x["Miss"] + x["Failed"] for x in methods.values()),
            "RPC counter partition",
        )
    for method in set(before) | set(end) | set(last):
        for col in ("Requests", "Ok", "Failed", "Miss", "Input", "Output"):
            check(
                0 <= count(before, method, col) <= count(end, method, col) <= count(last, method, col),
                "phase boundary",
            )
        if count(end, method) > count(before, method):
            check(method in ("status", "block", "broadcast_tx_sync"), "extraneous timed request")
    op = "broadcast_tx_sync"
    sent = sum(v[2] != -3 for v in row["Response"])
    unknown = sum(v[2] == -1 for v in row["Response"])
    check(
        not count(before, op) and sent - unknown <= count(end, op) <= count(last, op) <= sent,
        "transaction retransmission or incomplete accounting",
    )
    check(
        count(end, "block") - count(before, "block") >= len(row["Blocks"]), "missing observer requests"
    )
    return dict(
        pre_rpc_failed=total(before, "Failed"),
        sender_rpc_failed=total(end, "Failed") - total(before, "Failed"),
        collection_rpc_failed=total(last, "Failed") - total(end, "Failed"),
        timed_posts=count(end, op),
        sender_rpc=total(end, "Requests") - total(before, "Requests"),
        sender_request_bytes=total(end, "Input") - total(before, "Input"),
        sender_response_bytes=total(end, "Output") - total(before, "Output"),
    )


def check_transport(name, row, trace, fixture=None):
    timed = fixture is not None
    arm = name if timed else "T"
    roles = trace["roles"]
    check([x["role"] for x in roles] == list(range(5)), "role coverage")
    ids = trace["mesh"]["expected"]
    check(
        len(ids) == len(set(ids)) == 4 and all(re.fullmatch("[a-f0-9]{40}", v) for v in ids), "P2P IDs"
    )
    check(
        trace["mesh"]["observed"] == [sorted(x for j, x in enumerate(ids) if i != j) for i in range(4)],
        "P2P mesh",
    )
    ready = trace["ready"]["ready"]
    fixtures = trace["ready"]["fixture"]
    check(len(ready) == len(fixtures) == 5, "preflight coverage")
    check(
        len({x.get("net/config/genesis.json", x.get("genesis.json")) for x in fixtures}) == 1,
        "genesis agreement",
    )
    if timed:
        check(
            all(
                x.get("genesis.json", x.get("net/config/genesis.json"))
                == digest(b64(fixture["genesis"]))
                for x in fixtures
            ),
            "genesis binding",
        )
        check(
            digest(b"".join(b64(v) + b"\n" for v in fixture["inputs"])) == fixtures[4]["input.ndjson"],
            "input transfer",
        )
        reads = trace["reads"]
        check(
            reads["complete"]
            and reads["arm"] == name
            and reads["sender_record"] == postread.snapshot(row)
            and reads["planned"] == len(row["Response"])
            and reads["calls"] > 0,
            "sender record",
        )
    if arm == "T":
        check(len({x["rules.json"] for x in fixtures[:4]}) == 1, "rules agreement")
        pub, verified = proof_records(row, fixture, timed, roles)
    else:
        check(not any(x["proof"] for x in roles), "unexpected proof traffic")
    out = Counter()
    inc = Counter()
    counts = Counter()
    seen = Counter()
    linked = set()
    known = Counter()
    first = []
    warm = []
    unique_payloads = set()
    for i, x in enumerate(roles):
        check(
            x["alive"] == ({"link": None} if i == 4 else {"link": None, "app": None, "val": None}),
            "not all roles active",
        )
        expected = set(range(4)) if i == 4 else set(range(4)) - {i} if arm == "T" else set()
        check(set(map(int, ready[i])) == expected, "reachability")
        for values in ready[i].values():
            check(len(values) == (2 if timed else 3) and min(values) > 0, "readiness samples")
            first.append(values[0])
            warm += values[1:]
        check(
            len(x["links"]) == (2 if name == "link-outage" and i in (2, 3) else 1),
            "missing relay interval",
        )
        for part in x["links"]:
            check(part["Omitted"] == 0, "truncated evidence")
            for k, z in part["ByRoute"].items():
                side, kind, a, b = k.split("/")
                a = int(a)
                b = int(b)
                check(
                    side in ("out", "in")
                    and (i == a if side == "out" else i == b)
                    and b in range(4)
                    and (
                        (kind == "rpc" and a == 4)
                        or (kind == "proof" and arm == "T" and a in range(4) and a != b)
                    ),
                    "route identity",
                )
                check(
                    z["Requests"] == sum(z[t] for t in ("Ok", "Miss", "Failed"))
                    and all(type(y) == int and y >= 0 for y in z.values()),
                    "counter",
                )
                (out if side == "out" else inc)[kind, a, b] += z["Ok"]
                if side == "out":
                    for metric in ("Requests", "Ok", "Miss", "Failed", "Input", "Output"):
                        counts[kind + "_" + metric] += z[metric]
            for e in part["Evidence"]:
                a = e["From"]
                b = e["To"]
                check(
                    arm == "T" and i == a and a != b and a in range(4) and b in range(4),
                    "transfer endpoint",
                )
                match = re.fullmatch("/proof/([1-9][0-9]*)/([0-9]+)", e["Path"])
                check(match is not None, "proof path")
                h, r = map(int, match.groups())
                seen["proof", a, b] += 1
                vote = pub.get((b, "share", h, r))
                qc = pub.get((b, "cert", h, r))
                # A share and a certificate are published independently. An
                # earlier successful reply may contain just one of the two.
                pairs = [(vote, None), (None, qc), (vote, qc)]
                samples = [
                    (v, c)
                    for v, c in pairs
                    if (v or c)
                    and digest(enc(dict(Vote=v, Proof=c))) == e["Digest"]
                    and len(enc(dict(Vote=v, Proof=c))) == e["Length"]
                ]
                check(samples, "receipt mismatch")
                v, c = samples[0]
                if c or (b, h, r) in verified:
                    linked.add((a, b, h, r))
                    known["signed"] += 1
                    if h == 5 and r == 0:
                        known["target"] += 1
                unique_payloads.add(e["Digest"])
    check(all(inc[k] >= v for k, v in out.items()), "fewer peer successes than observed responses")
    check(
        all(seen[k] == v for k, v in out.items() if k[0] == "proof")
        and sum(seen.values()) == counts["proof_Ok"],
        "receipt coverage",
    )
    check(all(out["rpc", 4, j] > 0 for j in range(4)), "all four RPC roles must be observed")
    if not timed and name in (
        "one",
        "cycle",
        "two-cycles",
        "weighted",
        "no-quorum",
        "post-timeout",
        "offline",
        "cert-crash",
        "reproposal",
        "reproposal-crash",
        "lock-conflict",
        "bad-prefix",
        "gap-path",
        "gap-expiry",
        "cohort-fast",
        "mixed-cohort",
        "link-outage",
    ):
        check(known["target"] > 0, "missing signed height-5 cross-peer evidence")
    if not timed and name == "link-outage":
        action = {x["action"]: x for x in row["actions"]}
        p = action["partition"]
        check(
            p["published"] == 4
            and p["connected"] == 2
            and p["interval_ms"] >= 1500
            and not p["advanced"]
            and action["links-off"]["at_ms"] < p["at_ms"] < action["links-restored"]["at_ms"]
            and counts["proof_Failed"] > 0
            and {a for a, b, h, r in linked if h == 5 and r == 0} == set(range(4)),
            "cut and reconnection",
        )
    if not timed and name == "lock-conflict":
        slots = sorted(range(4), key=lambda i: row["genesis"][i]["address"])
        a, b, c, d = slots
        held = [
            i
            for i, p in enumerate(row["plans"])
            if any(
                z["ID"] == "r1-pair"
                and z["Point"] == "prevote-before-intent"
                and z["Height"] == 5
                and z["Round"] == 1
                for z in p
            )
        ]
        pair = next(x for x in row["actions"] if x["action"] == "two-prevotes")
        opened = next(x for x in row["actions"] if x["action"] == "release" and x["point"] == "r1-pair")
        check(
            sorted(held) == sorted([a, d])
            and pair["participants"] == [b, c]
            and pair["holding"] == [a, d]
            and pair["at_ms"] < opened["at_ms"]
            and row["target"] == c,
            "unconfirmed round-one schedule",
        )
        votes = [
            [
                z["data"]["block_id"]
                for z in row["events"][i]
                if z["event"] == "signed" and z["h"] == 5 and z["r"] == 1 and z["data"]["type"] == 1
            ]
            for i in (b, c)
        ]
        check(
            all(len(v) == 1 and v[0]["hash"] for v in votes)
            and votes[0] != votes[1]
            and votes[1][0] == row["blocks"][4]["block_id"],
            "competing signed prevotes",
        )
    if not timed and name == "mixed-cohort":
        action = {x["action"]: x for x in row["actions"]}
        check(action["proof-released"]["at_ms"] - action["proof-held"]["at_ms"] >= 1600, "cohort delay")
    paired = exchange_audit(roles)
    check(
        paired["paired"] == counts["proof_Ok"]
        and counts["proof_Failed"]
        == sum(
            paired[k]
            for k in (
                "proof_caller_closed",
                "proof_dial",
                "proof_peer_dial",
                "proof_timeout",
                "proof_other",
            )
        ),
        "proof exchange totals",
    )
    phases = {**timing_phases(row, trace), **resources(trace)} if timed else {}
    if timed:
        check(
            sum(x for k, x in phases.items() if k.endswith("_rpc_failed")) == counts["rpc_Failed"],
            "failed calls across phases",
        )
    return dict(
        **paired,
        **phases,
        rpc_ok=counts["rpc_Ok"],
        rpc_failures=counts["rpc_Failed"],
        proof_ok=counts["proof_Ok"],
        proof_failed=counts["proof_Failed"],
        proof_not_ready=counts["proof_Miss"],
        signed=known["signed"],
        unique_replies=len(unique_payloads),
        target=known["target"],
        distinct_pairs=len({(a, b) for a, b, h, r in linked}),
        proof_response_bytes=counts["proof_Output"],
        rpc_response_bytes=counts["rpc_Output"],
        routes=len(first),
        slowest_ready_us=max(first),
        slowest_warm_us=max(warm),
    )
