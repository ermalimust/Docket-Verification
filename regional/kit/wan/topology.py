"""Generate isolated, disposable testnet data for the five exact roles."""

import base64
import json
import os
import re
import subprocess
import tomllib

import agent
from agent import IPS, decode, digest, enc
from build import check, exe
from pinned import cohort, extended, gates


def convert(raw, i, ips, node_ids, recovery):
    # A Windows controller can prepare a Linux network. Normalize Go's
    # OS-specific TOML paths, leaving the pinned protocol parameters alone.
    txt = raw.decode().replace("\r\n", "\n").replace("\\\\", "/")
    for old, new in [
        ("tcp://127.0.0.1:26658", f"tcp://{IPS[i]}:26658"),
        ("tcp://127.0.0.1:26657", f"tcp://127.0.2.{21 + i}:26657"),
        ("tcp://0.0.0.0:26656", f"tcp://{ips[i]}:26656"),
    ]:
        check(txt.count(old) == 1, "unexpected Comet template")
        txt = txt.replace(old, new)
    paired = ",".join(node_ids[j] + "@" + ips[j] + ":26656" for j in range(4) if j != i)
    opts = {
        "persistent_peers": paired,
        "pex": False,
        "addr_book_strict": False,
        "timeout_commit": "230ms" if recovery else "100ms",
        "moniker": f"docket-v{i + 1}",
    }
    if recovery:
        opts.update(
            timeout_propose="950ms",
            timeout_prevote="450ms",
            timeout_precommit="380ms",
            timeout_propose_delta="50ms",
            timeout_prevote_delta="50ms",
            timeout_precommit_delta="50ms",
            discard_abci_responses=False,
        )
    for key, value in opts.items():
        txt, k = re.subn("(?m)^" + key + r" = .+$", key + " = " + json.dumps(value), txt)
        check(k == 1, "config field " + key)
    cfg = tomllib.loads(txt)
    check(
        cfg["proxy_app"] == "tcp://" + IPS[i] + ":26658" and cfg["priv_validator_laddr"] == "",
        "ABCI bind",
    )
    check(
        cfg["rpc"]["laddr"] == f"tcp://127.0.2.{21 + i}:26657"
        and not cfg["rpc"]["unsafe"]
        and not cfg["rpc"]["grpc_laddr"]
        and not cfg["rpc"]["pprof_laddr"],
        "RPC bind",
    )
    p = cfg["p2p"]
    check(
        p["laddr"] == "tcp://" + ips[i] + ":26656"
        and not p["pex"]
        and p["persistent_peers"] == paired
        and not p["seeds"]
        and not p.get("upnp")
        and not p.get("external_address"),
        "P2P",
    )
    check(not cfg["instrumentation"]["prometheus"] and "tcp://0.0.0.0:" not in txt, "public bind")
    for key in (
        "genesis_file",
        "priv_validator_key_file",
        "priv_validator_state_file",
        "node_key_file",
    ):
        check(
            "\\" not in cfg[key] and ".." not in cfg[key] and not cfg[key].startswith("/"),
            "cross-platform file name",
        )
    return txt.encode()


class Fixture:
    def __init__(self, fleet, home, size):
        self.f = fleet
        self.h = home

        def call(k, *args):
            env = {
                z: v
                for z, v in os.environ.items()
                if z.upper()
                in {
                    "SYSTEMROOT",
                    "WINDIR",
                    "PATH",
                    "TEMP",
                    "TMP",
                    "PATHEXT",
                    "LOCALAPPDATA",
                    "USERPROFILE",
                    "HOME",
                    "TMPDIR",
                }
            }
            r = subprocess.run(
                [exe(fleet.local, k), *args],
                cwd=home,
                env=dict(env, GOMAXPROCS="2"),
                capture_output=True,
                timeout=2400 if k == "control" else 120,
            )
            check(r.returncode == 0, k + " fixture generation failed")

        call(
            "native",
            "--home",
            "cli",
            "testnet",
            "--v",
            "4",
            "--n",
            "0",
            "--o",
            "net",
            "--populate-persistent-peers",
            "--starting-ip-address",
            IPS[0],
        )
        call("policytool", "keygen", "--out-dir", "p")
        self.raw = (self.node(0) / "config/genesis.json").read_bytes()
        self.g = json.loads(self.raw)
        vals = self.g["validators"]
        self.ids = [v["address"] for v in vals]
        self.order = sorted(range(4), key=self.ids.__getitem__)
        check(
            len(set(self.ids)) == len(vals) == 4 and all(int(v["power"]) == 1 for v in vals),
            "four equal validators required",
        )
        self.nodes = []
        for i in range(4):
            p = self.node(i)
            check(self.raw == (p / "config/genesis.json").read_bytes(), "different genesis")
            check(
                self.ids[i] == decode(p / "config/priv_validator_key.json")["address"],
                "signer identity",
            )
            node = decode(p / "config/node_key.json")
            pub = agent.b64(node["priv_key"]["value"])[-32:]
            self.nodes.append(digest(pub)[:40])
        check(len(set(self.nodes)) == 4, "node IDs")
        txt = tomllib.loads((self.node(0) / "config/config.toml").read_text(encoding="utf8"))
        check(
            set(txt["p2p"]["persistent_peers"].split(","))
            == {v + "@" + IPS[j] + ":26656" for j, v in enumerate(self.nodes)},
            "generated P2P identities",
        )
        pub = dict(
            Chain=self.g["chain_id"],
            Nodes=[
                dict(Address=v["address"], Power=v["power"], Host=IPS[i] + ":26659")
                for i, v in enumerate(vals)
            ],
        )
        (home / "public.json").write_bytes(enc(pub))
        call("keys", "public.json", "t")
        call(
            "control",
            "--dir",
            "p",
            "--mode",
            "generate",
            "--subjects",
            ",".join([self.ids[0]] * 3 + self.ids[1:]),
            "--n",
            str(size),
        )
        self.stream = (home / "p/input.ndjson").read_bytes()
        self.inputs = self.stream.splitlines()
        check(len(self.inputs) == size == len(set(self.inputs)), "input cardinality")
        self.rules = decode(home / "t/rules.json")
        self.public = dict(
            genesis=base64.b64encode(self.raw).decode(),
            inputs=[base64.b64encode(tx).decode() for tx in self.inputs],
            policy=decode(home / "p/policy-public.json"),
            rules=self.rules,
        )

    def node(self, i):
        return self.h / "net" / ("node" + str(i))

    def scenario(self, case):
        name = {"link-outage": "one", "lag": "after-finalize", "cohort-fast": "mixed-cohort"}.get(
            case, case
        )
        cls = cohort.Cohort if name == "mixed-cohort" else extended.Restart
        t = cls(self.f.local, None, name, 4, self.h)
        t.ids = self.ids
        t.order = self.order
        t.gen = self.g
        t.configure()
        t.inputs = self.inputs
        if case == "lock-conflict":
            # Keep two non-target prevotes from overtaking the restarted
            # validator. No block ID, vote value or lock is supplied.
            for i in (self.order[0], self.order[3]):
                t.plans[i].append(gates("prevote-before-intent", 5, 1, ID="r1-pair"))
        if case == "lag":
            for i in range(4):
                if i != t.target:
                    t.plans[i] = []
        if case == "link-outage":
            for p in t.plans:
                p.append(gates("before-publish"))
        return t

    def files(self, arm, t=None):
        rows = []
        for i in range(4):
            files = {k: (self.node(i) / k[4:]).read_bytes() for k in agent.BASE}
            key = "net/config/config.toml"
            files[key] = convert(files[key], i, self.f.ips, self.nodes, t is not None)
            if arm != "P":
                files["p/policy-public.json"] = (self.h / "p/policy-public.json").read_bytes()
            if arm == "T":
                for k in agent.TIM:
                    p = self.h / "t" / str(i) / k[6:] if k.startswith("local/") else self.h / "t" / k
                    files[k] = p.read_bytes()
                entry = json.loads(files["local/local.json"])
                check(
                    entry["Address"] == self.ids[i] and entry["Binding"] == IPS[i] + ":26659",
                    "T identity",
                )
                for j, a in enumerate(self.ids):
                    check(entry["Peers"][a] == IPS[j] + ":26659", "peer assignment")
                    if j != i:
                        entry["Peers"][a] = f"127.55.{i + 1}.{j + 1}:26659"
                files["local/local.json"] = enc(entry)
                if t is not None and t.case != "rolling":
                    files["lab/plan.json"] = enc(t.plans[i])
            rows.append(files)
        rows.append({"input.ndjson": self.stream, "genesis.json": self.raw})
        return rows

    def peers(self):
        seen = self.f.get("rpc", method="peers")
        self.mesh = {"expected": self.nodes, "observed": seen}
        return seen == [sorted(x for j, x in enumerate(self.nodes) if j != i) for i in range(4)]
