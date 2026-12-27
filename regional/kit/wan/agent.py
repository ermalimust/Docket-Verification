"""One SSH stdio session per role. No management socket, generic shell or file API."""

import base64
import contextlib
import gzip
import hashlib
import http.client
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from time import perf_counter as now

CAP = 190 << 20
VM = ["bridge", "native", "revised", "recovery", "control", "A-D-app", "T-app"]
LC = ["bridge", "sender", "bench.py", "compare.py", "evaluate.py", "postread.py", "run.py"]
BASE = [
    "net/config/node_key.json",
    "net/config/priv_validator_key.json",
    "net/config/config.toml",
    "net/config/genesis.json",
    "net/data/priv_validator_state.json",
]
TIM = ["local/timeout.key", "local/local.json", "local/head.json", "rules.json"]
IPS = ["127.0.0." + str(21 + i) for i in range(4)]


def need(x, s):
    if not x:
        raise RuntimeError(s)


def digest(b):
    return hashlib.sha256(b).hexdigest()


def enc(x):
    return json.dumps(x, separators=(",", ":"), allow_nan=False).encode()


def decode(p):
    return json.loads(p.read_bytes())


def b64(t):
    return base64.b64decode(t, validate=True)


def pack(x):
    return gzip.compress(enc(x), compresslevel=3, mtime=0)


def exact(n):
    b = sys.stdin.buffer.read(n)
    if len(b) != n:
        raise EOFError()
    return b


def answer(x=None, payload=b"", ok=True):
    f = sys.stdout.buffer
    f.write(enc(dict(ok=ok, reply=x, size=len(payload))) + b"\n")
    if payload:
        f.write(payload)
    f.flush()


def probe(addr, port, role):
    c = http.client.HTTPConnection(addr, port, timeout=5)
    try:
        t = now()
        c.request("GET", "/ready")
        r = c.getresponse()
        need(r.status == 200 and r.read() == str(role).encode(), "channel identity")
        return round((now() - t) * 1e6)
    finally:
        c.close()


class Agent:
    def __init__(self, root):
        self.root = root
        self.bin = root / "bin"
        self.bin.mkdir()
        self.p = {}
        self.logs = {}
        self.records = []
        self.i = None
        self.h = None
        self.c = None
        self.env = {
            k: v
            for k, v in os.environ.items()
            if k.upper()
            in {
                "SYSTEMROOT",
                "TEMP",
                "TMP",
                "COMSPEC",
                "PATHEXT",
                "PATH",
                "LOCALAPPDATA",
                "USERPROFILE",
                "WINDIR",
                "HOME",
                "TMPDIR",
            }
        }
        self.env["GOMAXPROCS"] = "2"
        self.ext = ".exe" if os.name == "nt" else ""
        self.packages = {}
        self.boot = now()

    def hello(self, m, data):
        need(self.i is None, "already active")
        i = m["index"]
        session = m["session"]
        need(type(i) is int and 0 <= i <= 4 and re.fullmatch("[a-f0-9]{32}", session), "identity")
        self.i = i
        self.session = session
        self.mode = m["mode"]
        self.addr = m["ip"]
        local = self.mode == "local"
        need(
            (self.mode == "private" and os.name == "posix" and os.geteuid() != 0) or local,
            "Linux non-root user required",
        )
        need(
            platform.machine().lower() in ("amd64", "x86_64") and sys.version_info >= (3, 10),
            "Python or CPU",
        )
        if m.get("localbin"):
            need(local, "local binaries only")
            self.bin = Path(m["localbin"]).resolve(strict=True)
        host = platform.node()
        if not local:
            ident = Path("/etc/machine-id").read_text().strip()
            if not re.fullmatch("[0-9a-f]{32}", ident) or len(set(ident)) < 2:
                need(m.get("lab") is True, "invalid machine-id")
                ident = "namespaces"
            host = ident
        ports = []
        if i == 4:
            ports = [(addr, 26657) for addr in IPS] + [(self.addr, 0)]
        else:
            ports = (
                [(self.addr, p) for p in (26656, 27657, 27659)]
                + [("127.0.2." + str(21 + i), 26657), (IPS[i], 26658), (IPS[i], 26659)]
                + [(f"127.55.{i + 1}.{j + 1}", 26659) for j in range(4) if j != i]
            )
        for addr, port in ports:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                else:
                    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                s.bind((addr, port))
        free = shutil.disk_usage(self.root).free
        need(free >= 1 << 30, "less than 1 GiB scratch space")
        return dict(
            role=i,
            host=digest((session + host).encode()),
            cpu=os.cpu_count(),
            freeGiB=free >> 30,
            python=platform.python_version(),
            platform=platform.system(),
            kernel=platform.release(),
            utc=time.time(),
        )

    def exe(self, k):
        need(k in self.packages, "unstaged program")
        return str(self.bin / (k + self.ext))

    def put(self, m, data):
        k = m["name"]
        need(k in (LC if self.i == 4 else VM) and k not in self.packages, "bundle member")
        p = (self.root / k) if k.endswith(".py") else (self.bin / (k + self.ext))
        if data:
            raw = gzip.decompress(data)
            need(len(raw) < 100 << 20 and digest(raw) == m["sha"], "transfer checksum")
            with p.open("xb") as f:
                f.write(raw)
            p.chmod(0o700)
        else:
            need(self.mode == "local" and not k.endswith(".py"), "missing program")
        h = digest(p.read_bytes())
        need(h == m["sha"], "installed checksum")
        self.packages[k] = h
        return h

    def issue(self, m, data):
        need(set(self.packages) == set(LC if self.i == 4 else VM), "staging incomplete")
        self.cert = (
            subprocess.check_output(
                [self.exe("bridge"), "issue", str(self.i), self.session],
                env=self.env,
                cwd=self.root,
                stderr=subprocess.DEVNULL,
                timeout=10,
            )
            .decode()
            .strip()
        )
        if self.i == 4:
            sys.path.insert(0, str(self.root))
        return self.cert

    def prepare(self, m, data):
        need(self.h is None and not self.p, "dirty trial")
        self.arm = arm = m["arm"]
        self.instrument = bool(m["instrument"])
        need(arm in ("P", "A", "D", "T") and (not self.instrument or arm == "T"), "arm")
        need(m["ips"][self.i] == self.addr and m["certs"][self.i] == self.cert, "own membership")
        cfg = dict(
            Self=self.i,
            Session=self.session,
            Mode=self.mode,
            IPs=m["ips"],
            Certificates=m["certs"],
            Timeout=arm == "T",
        )
        (self.root / "links.json").write_bytes(enc(cfg))
        self.h = Path(tempfile.mkdtemp(dir=self.root, prefix="net-"))
        self.logs = {}
        self.records = []
        files = json.loads(gzip.decompress(data))
        allowed = (
            ["input.ndjson", "genesis.json"]
            if self.i == 4
            else BASE
            + (["p/policy-public.json"] if arm != "P" else [])
            + (TIM if arm == "T" else [])
            + (["lab/plan.json"] if self.instrument else [])
        )
        need(sorted(files) == sorted(allowed), "manifest roles")
        expected = {}
        for k, v in files.items():
            p = self.h / k
            p.parent.mkdir(exist_ok=True, parents=True)
            raw = b64(v)
            p.write_bytes(raw)
            if k in (
                "genesis.json",
                "net/config/genesis.json",
                "rules.json",
                "input.ndjson",
                "p/policy-public.json",
            ):
                expected[k] = digest(raw)
        if self.i == 4:
            import run

            run.detach()
        return expected

    def run(self, k, cmd, extra=None):
        need(k not in self.p, "already started")
        link = k == "link"
        log = self.h / (k + ".log")
        self.logs[k] = log
        with log.open("ab") as f:
            self.p[k] = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE if link else subprocess.DEVNULL,
                stdout=subprocess.PIPE if link else f,
                stderr=f,
                cwd=self.root if link else self.h,
                env={**self.env, **(extra or {})},
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        if link:
            need(self.p[k].stdout.readline().strip() == b"listening", "relay startup")

    def launch(self, m, data):
        k = m["what"]
        i = self.i
        if k == "link":
            self.run("link", [self.exe("bridge"), "start"])
            return
        need(i < 4 and k in ["app", "val"], "validator role")
        env = {}
        if self.arm == "T":
            env["DOCKET_RULES"] = str(self.h / "rules.json")
        if k == "app":
            listen = "tcp://" + IPS[i] + ":26658"
            cmd = (
                [self.exe("control"), "--listen", listen, "--dir", "data"]
                if self.arm == "P"
                else [
                    self.exe("T-app" if self.arm == "T" else "A-D-app"),
                    "--listen",
                    listen,
                    "--state-dir",
                    "data",
                    "--policy-config",
                    "p/policy-public.json",
                ]
            )
        else:
            if self.arm == "T":
                env.update(DOCKET_LOCAL=str(self.h / "local"))
                if self.instrument:
                    env.update(DOCKET_LAB=str(self.h / "lab"))
            binary = {"T": "recovery", "D": "revised"}.get(self.arm, "native")
            cmd = [self.exe(binary), "--home", "net", "start", "--log_level", "error"]
        self.run(k, cmd, env)

    def ready(self, m, data):
        peers = {
            j: ((IPS[j], 26657) if self.i == 4 else (f"127.55.{self.i + 1}.{j + 1}", 26659))
            for j in range(4)
            if self.i == 4 or (j != self.i and self.arm == "T")
        }
        if not peers:
            return {}

        def measure(j):
            return [probe(*peers[j], j) for k in range(m["count"])]

        with ThreadPoolExecutor(len(peers)) as pool:
            return {j: r for j, r in zip(peers, pool.map(measure, peers), strict=True)}

    def linkstats(self, stop=False):
        p = self.p["link"]
        p.stdin.write(b"stop\n" if stop else b"stats\n")
        p.stdin.flush()
        res = json.loads(p.stdout.readline())
        if stop:
            need(p.wait(timeout=6) == 0, "relay stop")
            p.stdin.close()
            p.stdout.close()
            self.p.pop("link")
            self.records.append(res)
        return res

    def stop(self, k, strict=True):
        if k not in self.p:
            need(not strict, "missing " + k)
            return
        p = self.p[k]
        if strict:
            need(p.poll() is None, "already stopped " + k)
        if k == "link" and p.poll() is None:
            try:
                self.linkstats(True)
                return
            except Exception:
                if strict:
                    raise
        if p.poll() is None:
            p.kill()
        p.wait(timeout=10)
        self.p.pop(k, None)

    def crash(self, m, data):
        need(self.i < 4 and self.arm == "T", "role")
        self.stop("val")
        self.stop("app")
        if m.get("cut"):
            d = self.h / "net/data"
            pv = decode(d / "priv_validator_state.json")
            return dict(
                guard=decode(self.h / "local/head.json"),
                pv={k: pv.get(k) for k in ["height", "round", "step", "signature", "signbytes"]},
                wal_sha256=digest((d / "cs.wal/wal").read_bytes()),
                committed=decode(self.h / "data/accuchain-app-state.json")["height"],
            )

    def gate(self, m, data):
        need(self.instrument and self.i < 4, "no lab")
        op = m["action"]
        lab = self.h / "lab"
        if op == "plan":
            need("val" not in self.p, "cannot alter live gates")
            (lab / "plan.json").write_bytes(enc(m["plan"]))
            return
        if op == "release":
            key = m["key"]
            need(re.fullmatch("[a-z0-9-]{1,40}", key), "gate")
            (lab / (key + ".release")).write_text("ok")
            return
        need(op == "observe", "gate request")
        rows = self.events()
        return dict(
            hits=sorted(p.stem for p in lab.glob("*.hit")),
            share=(self.h / "local/share-5-0.json").exists(),
            conflict_votes=[
                z["data"]["block_id"]
                for z in rows
                if z["event"] == "signed" and z["h"] == 5 and z["r"] == 1 and z["data"]["type"] == 1
            ],
            steps=[
                [z["event"], z["h"], z["r"]]
                for z in rows
                if z["h"] >= 5 and (z["h"] <= 6 or z["event"] in ("barrier-open", "signed"))
            ],
        )

    def quarantine(self, m, data):
        # The six negative disk fixtures from the frozen matrix. There is
        # deliberately no path or arbitrary write input. Only a just-stopped
        # disposable, instrumented test chain ever enters this operation.
        need(
            self.instrument and self.arm == "T" and self.i < 4 and set(self.p) == {"link"},
            "not a stopped lab validator",
        )
        case = m["case"]
        root = self.h
        signer = root / "net/data/priv_validator_state.json"
        wal = root / "net/data/cs.wal/wal"
        guard = root / "local/head.json"
        path = {
            "wrong-hrs": signer,
            "no-wal": wal,
            "bad-wal": wal,
            "bad-prefix": root / "local/path-5-1.json",
            "bad-guard": guard,
            "no-guard": guard,
        }[case]
        need(
            path.is_file() and path.resolve().is_relative_to(root.resolve()) and not path.is_symlink(),
            "fixture scope",
        )
        raw = path.read_bytes()
        if case == "wrong-hrs":
            x = json.loads(raw)
            x["round"] += 1
            sample = enc(x)
        elif case == "no-wal":
            sample = b""
        elif case == "bad-wal":
            sample = raw[:-6]
        elif case == "bad-prefix":
            sample = raw.replace(b'"Slot":0', b'"Slot":1', 1)
        elif case == "bad-guard":
            sample = raw.replace(b'"Epoch":"', b'"Epoch":"0', 1)
        else:
            sample = None
        need(raw != sample, "unchanged negative fixture")
        offset = self.logs["val"].stat().st_size
        prior = len(self.events())
        if sample is None:
            path.rename(path.with_suffix(".preserved"))
        else:
            path.write_bytes(sample)
        before = digest(signer.read_bytes())
        try:
            self.launch({"what": "app"}, b"")
            time.sleep(0.35)
            self.launch({"what": "val"}, b"")
            status = self.p["val"].wait(timeout=20)
            text = self.logs["val"].read_bytes()[offset:].decode("utf8", "replace")
            hits = [
                v
                for v in (
                    "T recovery barrier",
                    "T signer admission",
                    "T replay stopped",
                    "T replay divergence",
                    "wrong timeout body",
                    "non-canonical value",
                    "unexpected EOF",
                    "invalid character",
                    "could not start consensus state",
                )
                if v.lower() in text.lower()
            ]
            need(status != 0 and hits, "explicit refusal required")
            delta = self.events()[prior:]
            need(
                not any(
                    e["event"] in ("intent", "signed", "barrier-open", "envelope", "expiry")
                    for e in delta
                ),
                "negative fixture admitted",
            )
            need(digest(signer.read_bytes()) == before, "signer changed on rejection")
            record = dict(
                node=self.i,
                reasons=hits,
                status=status,
                observations=len(delta),
                original_sha256=digest(raw),
                fault_sha256=digest(sample) if sample is not None else None,
                signer_unchanged=True,
            )
        finally:
            self.stop("val", False)
            self.stop("app", False)
            if sample is None:
                path.with_suffix(".preserved").replace(path)
            else:
                path.write_bytes(raw)
        need(path.read_bytes() == raw, "identical restoration required")
        return record

    def events(self):
        if self.h is None:
            return []
        p = self.h / "lab/events.ndjson"
        if not p.exists():
            return []
        return [json.loads(s) for s in p.read_bytes().split(b"\n")[:-1] if s]

    def health(self, m, data):
        live = {k: p.poll() for k, p in self.p.items()}
        tail = {}
        for k, path in self.logs.items():
            if k in live and (live[k] is not None or m.get("diagnose")):
                t = (
                    path.read_bytes()[-25000:]
                    .decode("utf8", "replace")
                    .replace(str(self.root), "<temporary>")
                )
                lines = [
                    l
                    for l in t.splitlines()
                    if re.search(
                        "panic:|T replay|T recovery|T signer|Error:|failed to start|consensus failure|unmarshal|unknown flag",
                        l,
                        re.I,
                    )
                ]
                tail[k] = [l[:225] for l in lines[-4:]]
        end = [[z["event"], z["h"], z["r"]] for z in self.events()[-6:]] if m.get("diagnose") else []
        return dict(live=live, tail=tail, end=end)

    def finish(self, m, data):
        if self.h is None:
            return {"role": self.i, "closed": True}
        alive = {k: p.poll() for k, p in self.p.items()}
        for k in ["sender", "val", "app", "link"]:
            self.stop(k, False)
        evidence = {}
        if self.i < 4:
            for path in (self.h / "local").glob("*.json"):
                if re.fullmatch(r"(share|cert)-[0-9]+-[0-9]+\.json", path.name):
                    evidence[path.stem] = decode(path)
        result = dict(
            role=self.i, alive=alive, events=self.events(), proof=evidence, links=self.records
        )
        shutil.rmtree(self.h)
        self.h = None
        return pack(result)

    def close(self):
        for k in list(self.p)[::-1]:
            with contextlib.suppress(Exception):
                self.stop(k, False)

    def poll(self, m, data):
        need(self.i == 4, "observer only")
        import run

        def height(j):
            try:
                z = run.endpoint(IPS[j], "status")
                return int(z["sync_info"]["latest_block_height"])
            except Exception:
                run.detach(IPS[j])
                return -1

        js = m.get("members", list(range(4)))
        need(len(js) == len(set(js)) and set(js) <= set(range(4)), "selection")
        with ThreadPoolExecutor(len(js)) as ex:
            return list(ex.map(height, js))

    def rpc(self, m, data):
        need(self.i == 4, "observer only")
        import run

        if m["method"] == "voted":
            for h in range(m["lo"], m["hi"]):
                a = run.endpoint(IPS[0], "commit", height=str(h))["signed_header"]["commit"]
                if any(
                    v["block_id_flag"] == 2 and v["validator_address"] == m["address"]
                    for v in a["signatures"]
                ):
                    return h
            return 0
        if m["method"] == "weight":
            items = (self.h / "input.ndjson").read_bytes().splitlines()
            for tx in items[:7]:
                need(
                    run.endpoint(IPS[0], "broadcast_tx_sync", tx=base64.b64encode(tx).decode())["code"]
                    == 0,
                    "claim rejected",
                )
            return 7
        need(m["method"] == "peers", "operation")
        return [
            sorted(x["node_info"]["id"] for x in run.endpoint(ip, "net_info")["peers"]) for ip in IPS
        ]

    def collect(self, m, data):
        need(self.i == 4 and self.arm == "T", "recovery observer")
        import run

        limit = m["limit"]
        need(9 <= limit <= 500, "record range")
        tips = []
        blocks = []
        commits = []
        roots = []
        states = []

        def readpeer(i):
            ids = []
            chain = []
            decoded = []
            for h in range(1, limit + 1):
                block = run.endpoint(IPS[i], "block", height=str(h))
                ids.append(block["block_id"]["hash"])
                result = run.endpoint(IPS[i], "block_results", height=str(h))
                attrs = [
                    e for e in result["finalize_block_events"] if e["type"] == "accuchain.scheduler.v1"
                ]
                need(len(attrs) == 1, "scheduler event")
                raw = b64(attrs[0]["attributes"][0]["value"])
                decoded.append(raw.decode())
                marker = json.loads(b64(block["block"]["data"]["txs"][-1]))
                need(
                    marker["app_hash"] == digest(raw).upper() == b64(result["app_hash"]).hex().upper(),
                    "state marker",
                )
                chain.append(marker["app_hash"])
                if i == 0:
                    blocks.append(block)
                    commits.append(
                        run.endpoint(IPS[i], "commit", height=str(h))["signed_header"]["commit"]
                    )
            return ids, chain, decoded

        with ThreadPoolExecutor(4) as pool:
            for ids, chain, decoded in pool.map(readpeer, range(4)):
                if tips:
                    need(states == decoded and tips[0] == ids, "peer mismatch")
                tips.append(ids)
                roots.append(chain)
                states = decoded
        return pack(dict(tips=tips, states=states, blocks=blocks, commits=commits, roots=roots))

    def telemetry(self, m, data):
        # Read only our own children. These two snapshots bracket the sender
        # process including its drain, never the post-run block downloads.
        if sys.platform != "linux":
            return {"os": platform.system(), "seconds": now()}
        import resource

        sample = {"os": "Linux", "seconds": now(), "children": {}}
        cpu = resource.getrusage(resource.RUSAGE_CHILDREN)
        sample["waited_cpu"] = cpu.ru_utime + cpu.ru_stime
        for name, p in self.p.items():
            need(p.poll() is None, "process missing in telemetry")
            proc = Path("/proc") / str(p.pid)
            fields = (proc / "stat").read_text().rsplit(")", 1)[1].split()
            item = dict(
                cpu=(int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK"),
                rss_pages=int(fields[21]),
                page_size=os.sysconf("SC_PAGE_SIZE"),
            )
            try:
                values = dict(x.split(": ", 1) for x in (proc / "io").read_text().splitlines())
                item["write_bytes"] = int(values["write_bytes"])
            except (OSError, KeyError):
                item["write_bytes"] = None
            sample["children"][name] = item
        return sample

    def measure(self, m, data):
        need(self.i == 4 and not self.instrument, "unmodified timer only")
        import run

        run.detach()
        rate = m["rate"]
        seconds = m["seconds"]
        need(rate in (0, 8, 32, 64, 128, 256, 512, 1024, 2048) and 1 <= seconds <= 60, "bad load")
        before = self.linkstats()["ByMethod"]
        self.run(
            "sender",
            [self.exe("sender"), "input.ndjson", self.arm, str(rate), str(seconds), "raw.json"],
        )
        code = self.p["sender"].wait(timeout=seconds + 85)
        need(code == 0, "sender exit " + str(code))
        self.p.pop("sender")
        self.measurement = (before, self.linkstats()["ByMethod"], rate * seconds)
        return {"finished": True}

    def postread(self, m, data):
        need(self.i == 4 and not self.instrument, "timed evidence only")
        import bench
        import postread

        before, after, count = self.measurement
        self.measurement = None
        data = (self.h / "input.ndjson").read_bytes().splitlines()
        g = decode(self.h / "genesis.json")
        need(len(data) >= count, "missing input")
        row = decode(self.h / "raw.json")
        need(
            set(row) == set(postread.SENDER)
            and all(set(b) == set(postread.BLOCK) for b in row["Blocks"]),
            "sender fields",
        )
        stats = dict(
            chain=g["chain_id"],
            arm=self.arm,
            planned=len(row["Response"]),
            sender_record=postread.snapshot(row),
            calls=0,
            renewed=[0] * 4,
            retried=[],
            gaps_ms=[],
            complete=False,
        )

        class Reader(bench.old.Request):
            def __init__(self, i=0):
                super().__init__(i)
                self.i = i
                self.last = None

            def fetch(self, method, params=None):
                need(method in postread.METHODS, "post-window read only")
                stats["calls"] += 1
                gap = 0 if self.last is None else now() - self.last
                if gap >= postread.IDLE:
                    self.close()
                    stats["renewed"][self.i] += 1
                    stats["gaps_ms"].append([self.i, method, int(1000 * gap)])
                try:
                    z = super().fetch(method, params)
                except (OSError, http.client.HTTPException) as e:
                    self.close()
                    stats["retried"].append([self.i, method, type(e).__name__])
                    z = super().fetch(method, params)
                self.last = now()
                return z

        bench.Request = Reader
        bench.observed(row, self.arm, data, g, self.h)
        need(stats["sender_record"] == postread.snapshot(row), "post-window mutation")
        stats["complete"] = True
        stats["pre"] = before
        stats["post"] = after
        return pack(dict(row=row, reads=stats))

    def handle(self, m, data):
        k = m["op"]
        if k == "disconnect":
            need(self.i < 4 and self.arm == "T", "role")
            self.stop("link")
            return
        need(
            k
            in (
                "hello",
                "put",
                "issue",
                "prepare",
                "launch",
                "ready",
                "gate",
                "health",
                "quarantine",
                "crash",
                "finish",
                "poll",
                "rpc",
                "measure",
                "telemetry",
                "postread",
                "collect",
            ),
            "operation",
        )
        return getattr(self, k)(m, data)


def hangup(signum, frame):
    raise SystemExit(128 + signum)


def serve():
    if os.name != "nt":
        import signal

        os.umask(0o077)
        signal.signal(signal.SIGHUP, hangup)
        signal.signal(signal.SIGTERM, hangup)
    with tempfile.TemporaryDirectory(prefix="docket-lab-") as tmp:
        agent = Agent(Path(tmp))
        try:
            while True:
                line = sys.stdin.buffer.readline(100000)
                if not line:
                    break
                m = json.loads(line)
                n = m.pop("size", 0)
                need(type(n) is int and 0 <= n <= CAP, "size")
                data = exact(n)
                if m["op"] == "close":
                    agent.close()
                    answer("closed")
                    return
                try:
                    x = agent.handle(m, data)
                    if isinstance(x, bytes):
                        answer(None, x)
                    else:
                        answer(x)
                except Exception as e:
                    where = e.__traceback__
                    while where.tb_next:
                        where = where.tb_next
                    msg = (
                        str(e)[:160].replace(str(agent.root), "<scratch>")
                        if isinstance(e, RuntimeError)
                        else ""
                    )
                    answer(
                        f"{type(e).__name__} in {where.tb_frame.f_code.co_name}:{where.tb_lineno} {msg}",
                        ok=False,
                    )
        finally:
            agent.close()


if __name__ == "__main__":
    serve()
