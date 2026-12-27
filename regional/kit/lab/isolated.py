"""Throwaway network/PID/mount namespaces for local Linux integration only.
Run via: sudo bash lab/test.sh <cache> <new-output> <flat|delay> <suite>
No public interface, host SSH edits, cloud hosts, password or downloaded keys.
"""

import json
import os
import pwd
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def call(*args, **kw):
    return subprocess.run(list(map(str, args)), check=True, **kw)


def quiet(*args):
    return call(*args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def key(name):
    quiet("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "temporary", "-f", name)
    return Path(str(name) + ".pub").read_text().strip()


def ensure(b, s):
    if not b:
        raise RuntimeError(s)


def main(tmp, cache, dest, profile, suite):
    ensure(os.getpid() == 1 and os.geteuid() == 0, "launch with lab/test.sh")
    ensure(
        subprocess.check_output(["ip", "-j", "link"]).count(b'"ifname"') == 1
        and json.loads(subprocess.check_output(["ip", "-j", "link"]))[0]["ifname"] == "lo",
        "empty outer network required",
    )
    ensure(profile in ("flat", "delay"), "choose flat or delay")
    ensure(not dest.exists() and dest.parent.is_dir(), "new output required")
    # The disposable identities exist only inside the private mount namespace.
    # Keep system account information untouched. No password login is used.
    ensure(
        not any(
            u.pw_uid in range(49631, 49637) or u.pw_name.startswith("dkttmp5") for u in pwd.getpwall()
        ),
        "temporary UID in use",
    )
    acct = tmp / "accounts"
    passwd = Path("/etc/passwd").read_text().rstrip() + "\n"
    homes = []
    tmp.chmod(0o755)
    for k in range(6):
        uid = 49631 + k
        home = tmp / ("home" + str(k))
        home.mkdir(mode=0o700)
        os.chown(home, uid, 65534)
        homes.append(home)
        passwd += f"dkttmp5{k}:*:{uid}:65534:isolated lab:{home}:/bin/sh\n"
    acct.write_text(passwd)
    acct.chmod(0o644)
    call("mount", "--bind", acct, "/etc/passwd")
    call("mount", "-t", "tmpfs", "-o", "nosuid,nodev,mode=755", "tmpfs", "/run")
    Path("/run/sshd").mkdir(mode=0o755)
    call("ip", "link", "set", "lo", "up")
    call("ip", "link", "add", "lan5", "type", "bridge")
    call("ip", "addr", "add", "10.93.0.1/16", "dev", "lan5")
    call("ip", "link", "set", "lan5", "up")
    ctl = homes[-1]
    who = 49636

    def as_controller(*args, **kw):
        return call(
            "setpriv",
            "--reuid",
            who,
            "--regid",
            "65534",
            "--clear-groups",
            "--no-new-privs",
            *args,
            env={
                "HOME": str(ctl),
                "USER": "dkttmp55",
                "PATH": "/usr/bin:/bin",
                "LANG": "C.UTF-8",
                "TMPDIR": str(ctl),
            },
            **kw,
        )

    client = ctl / "ephemeral"
    public = key(client)
    os.chown(client, who, 65534)
    cfg = ctl / "ssh_config"
    known = ctl / "known_hosts"
    aliases = json.loads((ROOT / "inventory.example.json").read_bytes())["roles"]
    out = ctl / "result"
    delays = [1, 1, 14, 23, 1] if profile == "delay" else [0] * 5
    config = f"Host *\n  IdentitiesOnly yes\n  IdentityFile {client}\n  UserKnownHostsFile {known}\n  GlobalKnownHostsFile /dev/null\n  Port 2222\n  StrictHostKeyChecking yes\n  BatchMode yes\n"
    keys = ""
    children = []
    status = 1
    try:
        for i, role in enumerate(["v1", "v2", "v3", "v4", "loadgen"]):
            row = aliases[role]
            ip = row["ip"]
            alias = row["ssh"]
            name = f"dkttmp5{i}"
            left = f"sw{i}"
            right = f"host{i}"
            proc = subprocess.Popen(["unshare", "-n", "--", "sleep", "infinity"])
            children.append(proc)
            limit = time.monotonic() + 5
            while os.readlink("/proc/self/ns/net") == os.readlink(f"/proc/{proc.pid}/ns/net"):
                ensure(time.monotonic() < limit, "namespace launch")
                time.sleep(0.01)
            ns = ["nsenter", "-t", str(proc.pid), "-n", "--"]
            call("ip", "link", "add", left, "type", "veth", "peer", "name", right)
            call("ip", "link", "set", left, "master", "lan5")
            call("ip", "link", "set", left, "up")
            call("ip", "link", "set", right, "netns", proc.pid)
            call(*ns, "ip", "link", "set", "lo", "up")
            call(*ns, "ip", "addr", "add", ip + "/16", "dev", right)
            call(*ns, "ip", "link", "set", right, "up")
            if delays[i]:
                call(
                    *ns,
                    "tc",
                    "qdisc",
                    "add",
                    "dev",
                    right,
                    "root",
                    "netem",
                    "delay",
                    str(delays[i]) + "ms",
                )
            auth = homes[i] / "authorized_keys"
            auth.write_text("restrict " + public + "\n")
            auth.chmod(0o600)
            os.chown(auth, 49631 + i, 65534)
            hostkey = tmp / f"identity-{i}"
            keys += f"[{ip}]:2222 " + key(hostkey) + "\n"
            config += f"Host {alias}\n  HostName {ip}\n  User {name}\n"
            server = tmp / f"server-{i}.conf"
            server.write_text(f"""ListenAddress {ip}
Port 2222
HostKey {hostkey}
PidFile {tmp}/pid-{i}
AuthorizedKeysFile {auth}
PubkeyAuthentication yes
PermitRootLogin no
PermitEmptyPasswords no
PasswordAuthentication no
AuthenticationMethods publickey
KbdInteractiveAuthentication no
UsePAM no
AllowUsers {name}
DisableForwarding yes
PermitTTY no
X11Forwarding no
UseDNS no
LogLevel ERROR
ClientAliveInterval 20
ClientAliveCountMax 3
""")
            call(*ns, "/usr/sbin/sshd", "-t", "-f", server)
            children.append(subprocess.Popen([*ns, "/usr/sbin/sshd", "-D", "-e", "-f", str(server)]))
        cfg.write_text(config)
        known.write_text(keys)
        for f in (cfg, known):
            os.chown(f, who, 65534)
            f.chmod(0o600)
        time.sleep(0.25)
        ensure(all(z.poll() is None for z in children), "local SSH daemon startup")
        # Read-only copy of public driver and binaries for the unprivileged controller.
        kit = tmp / "driver"
        shutil.copytree(
            ROOT, kit, ignore=shutil.ignore_patterns("__pycache__", ".git", "*.pem", "*.key")
        )
        image = tmp / "cache/linux-amd64"
        shutil.copytree(cache / "linux-amd64", image)
        for p in [kit, *kit.rglob("*"), image.parent, image, *image.iterdir()]:
            p.chmod(0o755 if p.is_dir() or p.parent == image else 0o644)
        print("ISOLATED", profile, "egress ms", delays, flush=True)
        args = [
            "python3",
            "-B",
            kit / "wan/run5.py",
            "--cache",
            image.parent,
            "--output",
            out,
            "--inventory",
            kit / "inventory.example.json",
            "--ssh-config",
            cfg,
            "--lab",
            profile,
            "--suite",
            suite,
        ]
        as_controller(*args, cwd=ctl)
        status = 0
    finally:
        for z in children[::-1]:
            if z.poll() is None:
                z.terminate()
        for z in children:
            try:
                z.wait(timeout=3)
            except subprocess.TimeoutExpired:
                z.kill()
                z.wait()
        if out.exists():
            ensure(not any(f.is_symlink() for f in out.rglob("*")), "unexpected link")
            shutil.copytree(out, dest)
            (dest / "lab.json").write_text(
                json.dumps(
                    dict(
                        environment="isolated-linux-ssh",
                        profile=profile,
                        egress_ms=delays,
                        ssh_hosts=5,
                        network_namespaces=5,
                        suite=suite,
                        exit=status,
                    ),
                    indent=2,
                )
                + "\n"
            )
            if "SUDO_UID" in os.environ:
                uid = int(os.environ["SUDO_UID"])
                gid = int(os.environ["SUDO_GID"])
                for p in [dest, *dest.rglob("*")]:
                    os.chown(p, uid, gid)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="dkt-isolation-") as tmp:
        main(Path(tmp), Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve(), *sys.argv[3:])
