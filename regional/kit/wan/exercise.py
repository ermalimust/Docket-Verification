"""Closed-loop operations against live validators and the independent observer."""

import json
from time import perf_counter as now
from time import sleep

from agent import b64
from build import check
from fleet import parallel
from pinned import extended, gates, rolling

V = range(4)
FAULTS = (
    tuple(extended.matrix[4])
    + tuple(extended.gaps)
    + ("cohort-fast", "mixed-cohort", "lag", "link-outage", "rolling")
)


def begin(f, ids=V):
    f.many("launch", ids, what="app")
    sleep(0.35)
    f.many("launch", ids, what="val")


def wait(f, fn, label, sec=60):
    last = 0
    until = now() + sec
    while now() < until:
        if fn():
            return
        if now() > last + 1.2:
            f.check()
            last = now()
        sleep(0.065)
    raise TimeoutError(label)


def common(f, n, ids=V):
    wait(f, lambda: min(f.get("poll", members=list(ids))) >= n, "common height " + str(n), 90)


def fullmesh(fix):
    wait(fix.f, fix.peers, "full persistent peer mesh", 40)


class Exercise:
    def __init__(self, fix, case, rep):
        self.f = fix.f
        self.fix = fix
        self.name = case
        self.t = t = fix.scenario(case)
        self.rep = rep
        self.cuts = []
        self.limit = 9
        self.note = t.note

    def gate(self, ids=V):
        return self.f.many("gate", ids, action="observe")

    def hold(self, key, ids=V):
        wait(self.f, lambda: all(key in x["hits"] for x in self.gate(ids).values()), "hold " + key)

    def release(self, key, ids=V):
        self.f.many("gate", ids, action="release", key=key)
        self.note("release", point=key)

    def crash(self, i, cut=True):
        x = self.f.call(i, "crash", cut=cut)
        self.note("terminate", key="val" + str(i))
        self.note("terminate", key="app" + str(i))
        return x

    def restart(self, i):
        begin(self.f, [i])
        self.note("restart", node=i)

    def stop_and_resume(self, i, signal, h=5, r=0):
        self.t.cut = self.crash(i)
        if self.t.negative:
            neg = self.f.call(i, "quarantine", case=self.name)
            self.note("quarantined", **neg)
            self.note("restore-identical", node=i)
        self.restart(i)
        wait(self.f, lambda: [signal, h, r] in self.gate([i])[i]["steps"], "resume signal")
        self.note("admitted", node=i, height=h, round=r)

    def scenario(self):
        t = self.t
        f = self.f
        i = t.target
        name = self.name
        if name == "weighted":
            check(f.get("rpc", method="weight") == 7, "weight input")
        if name == "offline":
            self.hold("absent", [i])
            t.cut = self.crash(i)
            common(f, 6, [j for j in V if j != i])
            self.note("absent-through", h=6, node=i)
            self.restart(i)
        if name == "lag":
            self.hold(t.point, [i])
            self.note("held", point=t.point, node=i)
            t.cut = self.crash(i)
            common(f, 7, [j for j in V if i != j])
            self.note("absent-through", node=i, h=7)
            self.restart(i)

            def first_event(key, h):
                return next((v for v in self.gate([i])[i]["steps"] if v[0] == key and v[1] >= h), None)

            wait(f, lambda: first_event("barrier-open", 6), "sync reentry")
            _, height, r = first_event("barrier-open", 6)
            self.note("entered", node=i, height=height, round=r)
            wait(f, lambda: first_event("signed", height), "return vote after sync")
            _, h, r = first_event("signed", height)
            self.note("voted", node=i, height=h, round=r)
            self.limit = max(9, h + 1)
            return
        if name in extended.gaps:
            self.hold(t.point)
            self.note("held", point=t.point, node=i)
            self.stop_and_resume(i, "barrier-open", 5, t.round)
            if name in ("gap-prevote", "gap-lock"):
                wait(
                    f,
                    lambda: ["resume-vote", 5, t.round] in self.gate([i])[i]["steps"],
                    "unsealed vote",
                )
            self.release(t.point)
            return
        if t.lockcase or t.after:
            part = [j for j in V if any(e["Point"] == t.point for e in t.plans[j])]
            self.hold(t.point, part)
            self.note("held", point=t.point, node=i)
            self.stop_and_resume(
                i,
                "barrier-open" if t.after else "resume-vote",
                6 if t.after else 5,
                0 if t.after else t.round,
            )
            self.release(t.point)
            if name == "lock-conflict":
                a, b, c, d = t.order
                check(c == i, "lock owner")
                self.hold("r1-pair", [a, d])

                def both():
                    samples = self.gate([b, c])
                    return all(x["conflict_votes"] for x in samples.values())

                wait(f, both, "round-one prevote coverage", 40)
                self.note("two-prevotes", participants=[b, c], holding=[a, d])
                self.release("r1-pair", [a, d])
        if name in ("no-quorum", "post-timeout", "link-outage"):
            part = [j for j in V if any(e["Point"] == "before-publish" for e in t.plans[j])]
            self.hold("before-publish", part)
            if name == "post-timeout":
                self.stop_and_resume(i, "barrier-open")
            elif name == "no-quorum":
                wait(f, lambda: sum(x["share"] for x in self.gate().values()) == 2, "two shares")
                t0 = now()
                sleep(1.55)
                z = self.gate()
                visible = sum(x["share"] for x in z.values())
                check(
                    visible == 2
                    and all(
                        not any(y[0] == "advance" and y[1] == 5 for y in x["steps"]) for x in z.values()
                    ),
                    "advanced below q",
                )
                self.note("no-quorum", published=visible, interval_ms=int(1000 * (now() - t0)))
            else:
                # Cut two relays. All four P2P validators and ABCI processes
                # remain online. A single connected pair cannot form q=3.
                disconnected = [2, 3]
                f.many("disconnect", disconnected)
                self.note("links-off", peers=disconnected)
                self.release("before-publish", part)
                wait(f, lambda: all(x["share"] for x in self.gate().values()), "four timeout votes")
                t0 = now()
                sleep(1.6)
                z = self.gate()
                check(
                    all(
                        x["share"] and not any(e[0] == "advance" and e[1] == 5 for e in x["steps"])
                        for x in z.values()
                    ),
                    "advanced during cut",
                )
                check(f.get("poll", members=[0, 1]) == [4, 4], "progress during isolation")
                f.check()
                self.note(
                    "partition",
                    published=4,
                    connected=2,
                    interval_ms=int(1000 * (now() - t0)),
                    advanced=False,
                )
                f.many("launch", disconnected, what="link")
                f.many("ready", count=1)
                self.note("links-restored")
                return
            self.release("before-publish", part)
        if name in ("mixed-cohort", "cohort-fast"):
            self.cohort()

    def cohort(self):
        t = self.t
        f = self.f
        self.hold("before-publish", t.live)
        self.note("held", point="before-publish", holders=t.H, delayed=t.W, absent=t.S)
        for i in t.S:
            self.crash(i, False)
        # Issue the three abrupt stops concurrently. Record each durable cut
        # while none can resume. Only lab instructions change before restart.
        results = f.many("crash", t.live, cut=True)
        for i in t.live:
            self.note("terminate", key="val" + str(i))
            self.note("terminate", key="app" + str(i))
            last = results[i]["guard"]["Head"]["Entries"][-1]
            check(
                last["Kind"] == "timeout"
                and last["Height"] == 5
                and last["Round"] == 0
                and bool(last["Lock"]) == (i in t.H),
                "unexpected precommit split",
            )
        self.note("all-stopped", sealed=[results[i] for i in t.live])
        check(not any(z["share"] for z in self.gate().values()), "share before restart")
        parallel(
            V,
            lambda i: f.call(
                i,
                "gate",
                action="plan",
                plan=[gates("proof-ready", 5, 1)]
                if i in t.live and self.name == "mixed-cohort"
                else [],
            ),
        )
        begin(f, t.live)
        self.note("reconnected", members=t.live)
        if self.name == "mixed-cohort":
            self.hold("proof-ready", t.live)
            self.note("proof-held")
            sleep(1.65)
            f.check()
            self.release("proof-ready", t.live)
            self.note("proof-released")
        common(f, 5, t.live)
        self.note("decided-before-return", h=5, members=t.live)
        for i in t.S:
            self.restart(i)

    def rotate(self):
        self.limit = 5
        f = self.f
        for i, delay in rolling.schedule(4, self.rep):
            common(f, self.limit)
            sleep(delay / 1000)
            cut = self.crash(i)
            past = max(
                self.limit, int(cut["pv"]["height"]), cut["guard"]["Head"]["Height"], cut["committed"]
            )
            common(f, past + 2, [j for j in V if i != j])
            self.note("absent-through", h=past + 2, node=i)
            self.restart(i)

            def signed(past=past, i=i):
                h = min(f.get("poll"))
                if h <= past + 3:
                    return False
                self.vote = f.get("rpc", method="voted", lo=past + 3, hi=h, address=self.t.ids[i])
                return self.vote > 0

            wait(f, signed, "return signature", 85)
            self.cuts.append(
                dict(peer=i, delay=delay, start=self.limit, absent=past + 2, voted=self.vote, cut=cut)
            )
            self.note("returned", h=self.vote, node=i)
            self.limit = self.vote + 2
            print("rotation", len(self.cuts), "v" + str(i + 1), "signed", self.vote, flush=True)

    def perform(self):
        t = self.t
        f = self.f
        ready = f.begin("T", self.fix.files("T", t), self.name != "rolling", 3)
        begin(f)
        self.note("started")
        common(f, 2)
        if self.name == "rolling":
            self.rotate()
        else:
            self.scenario()
        common(f, self.limit + 1)
        fullmesh(self.fix)
        row = f.get("collect", limit=self.limit, deadline=360)
        f.check()
        roles = f.finish()
        creation = len(json.loads(b64(row["blocks"][4]["block"]["data"]["txs"][0]))["Path"])
        self.note("target", creation=creation, decision=int(row["commits"][4]["round"]))
        events = [[v for v in x.pop("events") if v["h"] <= self.limit] for x in roles]
        check(not events.pop(), "loadgen trace")
        check(
            not any(e["event"] in ("listener-failure", "intent-collision") for z in events for e in z),
            "protocol diagnostic",
        )
        row.update(
            version="WAN5-T",
            n=4,
            case=t.case,
            scenario=self.name,
            genesis=t.gen["validators"],
            rules=self.fix.rules,
            target=t.target,
            cut=t.cut,
            plans=t.plans,
            actions=t.actions,
            events=events,
        )
        if self.cuts:
            row.update(rolling=self.cuts)
        return row, dict(ready=ready, roles=roles, mesh=self.fix.mesh)


def timed(fix, arm, rate, seconds):
    f = fix.f
    ready = f.begin(arm, fix.files(arm), False, 2)
    begin(f)
    common(f, 6)
    fullmesh(fix)
    f.check()
    start = f.many("telemetry")
    check(
        f.get("measure", rate=rate, seconds=seconds, deadline=seconds + 115)["finished"],
        "sender process",
    )
    end = f.many("telemetry")
    resources = [[start[i], end[i]] for i in range(5)]
    measured = f.get("postread", deadline=1200)
    f.check()
    roles = f.finish()
    check(not any(x.pop("events") for x in roles), "timed lab traces")
    return measured["row"], dict(
        ready=ready, roles=roles, reads=measured["reads"], mesh=fix.mesh, resources=resources
    )
