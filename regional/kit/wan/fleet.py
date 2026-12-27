"""A five-role fleet, localhost or five individually pinned SSH hosts."""

import base64
import contextlib
import gzip
import ipaddress
import json
import re
import secrets
import shlex
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import agent
from build import ROOT, check, exe, platform_id, sha, validate

ALL_ROLES = tuple(range(5))
ROLES = ("v1", "v2", "v3", "v4", "loadgen")
REGIONS = ("beijing", "beijing", "shanghai", "shenzhen", "beijing")
LOOP = ["127.93.0." + str(k) for k in (11, 12, 13, 14, 24)]
RANGES = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
BOOTSTRAP = 'import sys;f=sys.stdin.buffer;n=int(f.readline());assert 0<n<131072;exec(compile(f.read(n),"<docket-agent>","exec"))'
HERE = Path(__file__).resolve().parent


def read_json_unique(path):
    def unique(items):
        d = dict(items)
        check(len(d) == len(items), "duplicate config key")
        return d

    return json.loads(path.read_bytes(), object_pairs_hook=unique)


def inventory(path):
    if path is None:
        return LOOP, [], []
    doc = read_json_unique(path)
    check(set(doc) == {"roles"}, "only roles in inventory")
    hosts = doc["roles"]
    check(set(hosts) == set(ROLES), "expected v1,v2,v3,v4,loadgen")
    ips = []
    aliases = []
    regions = []
    for role, region in zip(ROLES, REGIONS, strict=True):
        x = hosts[role]
        check(set(x) == {"ip", "ssh", "region"} and x["region"] == region, "role / region " + role)
        ip = ipaddress.ip_address(x["ip"])
        check(
            str(ip) == x["ip"] and ip.version == 4 and any(ip in subnet for subnet in RANGES),
            "use routed RFC1918 IPv4 only",
        )
        check(re.fullmatch("[a-zA-Z][a-zA-Z0-9._-]{0,62}", x["ssh"]), "invalid SSH alias")
        ips.append(x["ip"])
        aliases.append(x["ssh"])
        regions.append(x["region"])
    check(
        len(set(ips)) == 5 and len({a.lower() for a in aliases}) == 5,
        "one private address and SSH alias per role",
    )
    return ips, aliases, regions


def program_files():
    return {
        k: ROOT / ("code/recovery3" if k in ("compare.py", "run.py") else "code/final") / k
        for k in agent.LC
        if k.endswith(".py")
    }


def ssh_command(alias, config):
    check(config and config.is_file(), "supply private SSH config with pinned known_hosts")
    key = [
        "ssh",
        "-T",
        "-F",
        str(config.resolve()),
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "PasswordAuthentication=no",
        "-o",
        "KbdInteractiveAuthentication=no",
        "-o",
        "ForwardAgent=no",
        "-o",
        "ClearAllForwardings=yes",
        "-o",
        "ForwardX11=no",
        "-o",
        "ControlMaster=no",
        "-o",
        "ControlPath=none",
        "-o",
        "ConnectTimeout=15",
        "-o",
        "ServerAliveInterval=15",
        "-o",
        "ServerAliveCountMax=4",
        "-o",
        "UpdateHostKeys=no",
        "-o",
        "PermitLocalCommand=no",
        "-o",
        "LogLevel=ERROR",
        alias,
    ]
    return key + ["python3 -B -I -u -c " + shlex.quote(BOOTSTRAP)]


def parallel(ids, fn):
    ids = list(ids)
    check(ids and len(set(ids)) == len(ids) and set(ids) <= set(range(5)), "role subset")
    with ThreadPoolExecutor(len(ids)) as pool:
        return dict(zip(ids, pool.map(fn, ids), strict=True))


class Remote:
    def __init__(self, i, cmd, script):
        self.i = i
        self.proc = None
        self.dead = False
        self.proc = p = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            bufsize=1024 * 256,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            p.stdin.write(str(len(script)).encode() + b"\n" + script)
            p.stdin.flush()
        except BaseException:
            self.abort()
            raise

    def abort(self):
        self.dead = True
        if self.proc and self.proc.poll() is None:
            with contextlib.suppress(Exception):
                self.proc.kill()

    def send(self, op, payload=b"", deadline=90, **kw):
        if self.dead:
            raise RuntimeError(ROLES[self.i] + " disconnected")
        timer = threading.Timer(deadline, self.abort)
        timer.daemon = True
        timer.start()
        p = self.proc
        try:
            p.stdin.write(agent.enc(dict(kw, op=op, size=len(payload))) + b"\n")
            if payload:
                p.stdin.write(payload)
            p.stdin.flush()
            line = p.stdout.readline(1 << 20)
            if not line:
                raise EOFError()
            resp = json.loads(line)
            check(0 <= resp["size"] <= agent.CAP, "frame bounds")
            if not resp["ok"]:
                raise RuntimeError(ROLES[self.i] + " " + op + ": " + str(resp["reply"]))
            if not resp["size"]:
                return resp["reply"]
            payload = p.stdout.read(resp["size"])
            if len(payload) != resp["size"]:
                raise EOFError()
            return json.loads(gzip.decompress(payload))
        except (EOFError, ValueError, OSError) as exc:
            self.abort()
            raise RuntimeError(
                ROLES[self.i] + " " + op + ": no valid agent reply (SSH, session or deadline)"
            ) from exc
        finally:
            timer.cancel()

    def close(self):
        p = self.proc
        if p.poll() is None:
            with contextlib.suppress(Exception):
                self.send("close", deadline=10)
        with contextlib.suppress(Exception):
            p.stdin.close()
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.abort()
            p.wait(timeout=5)
        p.stdout.close()
        return p.returncode


class Fleet:
    def __init__(self, a):
        self.ips, self.aliases, self.regions = inventory(a.inventory)
        self.cache = a.cache.resolve()
        self.mode = "private" if self.aliases else "local"
        self.lab = a.lab
        self.kind = ("isolated-linux-ssh" if a.lab else "five-host-ssh") if self.aliases else "loopback"
        check(not a.lab or self.aliases, "lab requires SSH inventory")
        check(bool(self.aliases) == bool(a.ssh_config), "SSH config and inventory are a pair")
        self.cfg = a.ssh_config
        self.host = platform_id()
        self.target = "linux-amd64" if self.aliases else self.host
        self.local = self.cache / self.host
        self.bin = self.cache / self.target
        self.pinned = {
            system: validate(self.cache, system) for system in sorted({self.host, self.target})
        }
        self.session = secrets.token_hex(16)
        self.clients = {}
        self.certs = []
        self.info = {}
        self.proof = {}

    def call(self, i, op, **kw):
        return self.clients[i].send(op, **kw)

    def many(self, op, ids=ALL_ROLES, **kw):
        return parallel(ids, lambda i: self.call(i, op, **kw))

    def get(self, op, **kw):
        return self.call(4, op, **kw)

    def setup(self):
        scripts = program_files()
        script = (HERE / "agent.py").read_bytes()

        def connect(i):
            cmd = (
                ssh_command(self.aliases[i], self.cfg)
                if self.aliases
                else [sys.executable, "-B", "-I", "-u", "-c", BOOTSTRAP]
            )
            self.clients[i] = Remote(i, cmd, script)
            start = time.time()
            result = self.call(
                i,
                "hello",
                index=i,
                session=self.session,
                mode=self.mode,
                ip=self.ips[i],
                lab=bool(self.lab),
                localbin="" if self.aliases else str(self.bin),
            )
            end = time.time()
            remote = result.pop("utc")
            check(start - 3 <= remote <= end + 3, "check clock synchronization " + ROLES[i])
            result["handshakeMs"] = round((end - start) * 1e3)
            return result

        self.info = parallel(range(5), connect)
        if self.aliases:
            check(all(x["platform"] == "Linux" for x in self.info.values()), "Linux servers only")
            if not self.lab:
                check(
                    len({x["host"] for x in self.info.values()}) == 5, "distinct machine IDs required"
                )
        self.proof = {}
        for k in dict.fromkeys(agent.VM + agent.LC):
            ids = [i for i in range(5) if k in (agent.LC if i == 4 else agent.VM)]
            f = scripts[k] if k in scripts else exe(self.bin, k)
            h = sha(f)
            if k not in scripts:
                check(h == self.pinned[self.target]["files"][k], "binary changed during staging")
            data = (
                gzip.compress(f.read_bytes(), compresslevel=2, mtime=0)
                if self.aliases or k in scripts
                else b""
            )
            rows = self.many("put", ids, name=k, sha=h, payload=data, deadline=480)
            check(set(rows.values()) == {h}, "transfer check")
            self.proof[k] = dict(sha256=h, roles=ids)
        self.certs = list(self.many("issue").values())
        check(len(set(self.certs)) == 5, "unique relay certificates")
        for i, c in enumerate(self.certs):
            self.info[i]["leaf"] = agent.digest(agent.b64(c))
        return dict(mode=self.kind, hosts=list(self.info.values()), staged=self.proof)

    def begin(self, arm, files, instrument=False, repeat=1):
        def prepare(i):
            src = files[i]
            payload = agent.pack({k: base64.b64encode(raw).decode() for k, raw in src.items()})
            expected = self.call(
                i,
                "prepare",
                payload=payload,
                arm=arm,
                instrument=instrument,
                ips=self.ips,
                certs=self.certs,
                deadline=160,
            )
            check(all(agent.digest(src[k]) == h for k, h in expected.items()), "remote file checksum")
            return expected

        out = parallel(range(5), prepare)
        self.many("launch", what="link")
        ready = self.many("ready", count=repeat)
        return dict(fixture=list(out.values()), ready=list(ready.values()))

    def check(self, ids=ALL_ROLES):
        rows = self.many("health", ids)
        for i, z in rows.items():
            check(
                all(s is None for s in z["live"].values()), ROLES[i] + " child ended: " + repr(z)[:500]
            )

    def show(self):
        for i in self.clients:
            try:
                row = self.call(i, "health", diagnose=True, deadline=4)
                print(ROLES[i], str(row)[:440], flush=True)
            except Exception:
                print(ROLES[i], "unavailable", flush=True)

    def finish(self):
        return list(self.many("finish", deadline=120).values())

    def __enter__(self):
        try:
            self.manifest = self.setup()
        except BaseException:
            self.__exit__(1, None, None)
            raise
        return self

    def __exit__(self, t, e, tb):
        if self.clients:
            codes = parallel(self.clients, lambda i: self.clients[i].close())
            if not t:
                check(not any(codes.values()), "agent shutdown " + str(codes))
