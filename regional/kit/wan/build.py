"""Build offline from a pinned v1.0.0 tree + a separate relay. No host install."""

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGETS = ("windows-amd64", "linux-amd64")


def read(p):
    return json.loads(p.read_bytes())


def check(x, msg):
    if not x:
        raise RuntimeError(msg)


def sha(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def dump(p, obj):
    p.write_bytes((json.dumps(obj, sort_keys=True, indent=2) + "\n").encode())


def platform_id():
    check(platform.machine().lower() in ("x86_64", "amd64"), "only amd64 controllers")
    host = platform.system().lower() + "-amd64"
    check(host in TARGETS, "Windows or Linux controller required")
    return host


def exe(directory, name):
    return directory / (name + (".exe" if directory.name == "windows-amd64" else ""))


def sources():
    pin = read(ROOT / "PIN.json")
    check(pin["commit"] == "a5e94161864c3010f1d1d4ba9d99783ef400ab65", "tag")
    for f, h in pin["files"].items():
        check(sha(ROOT / f) == h, "pinned source mismatch " + f)
    return {
        str(f.relative_to(ROOT).as_posix()): sha(f)
        for f in [
            ROOT / "expected.json",
            ROOT / "PIN.json",
            ROOT / "relay/go.mod",
            ROOT / "relay/main.go",
            ROOT / "relay/checksums.json",
        ]
    }


def validate(cache, system):
    d = cache / system
    x = read(d / "build.json")
    check(x["platform"] == system and x["source"] == sources(), "source identity")
    expected = read(ROOT / "expected.json")[system]
    check(set(x["files"]) == set(expected) | {"bridge"}, "build inventory")
    check(x["files"]["bridge"] == read(ROOT / "relay/checksums.json")[system], "relay checksum")
    for k, h in x["files"].items():
        check((k == "bridge" or h == expected[k]) and sha(exe(d, k)) == h, "binary mismatch " + k)
    return x


def build(a):
    record = sources()
    native = platform_id()
    work = a.work.resolve()
    check("onedrive" not in str(work).lower(), "use a new short, local directory outside OneDrive")
    env = dict(
        os.environ,
        CGO_ENABLED="0",
        GOTOOLCHAIN="local",
        GOENV="off",
        GOWORK="off",
        GOFLAGS="-buildvcs=false",
        GOAMD64="v1",
        GOMAXPROCS="4",
    )
    for k in ("GOOS", "GOARCH"):
        env.pop(k, None)

    def call(cmd, cwd=ROOT, e=env):
        subprocess.run(list(map(str, cmd)), cwd=cwd, env=e, check=True)

    go = subprocess.check_output(["go", "version"], env=env).decode().strip()
    check("go1.26.5" in go, "Go 1.26.5 required")
    call(["go", "test", "-count=1", "./..."], ROOT / "relay")
    work.mkdir(exist_ok=False, parents=True)
    orig = a.existing.resolve() if a.existing else work / "base"
    if not a.existing:
        call([sys.executable, "-B", ROOT / "code/final/rebuild.py", orig])
    ref = read(ROOT / "evidence/recovery3/freeze.json")
    for k, h in ref["build"]["sources"].items():
        check(sha(orig / "t" / k) == h, "T sources " + k)
    platform_targets = sorted({native, "linux-amd64"})
    stock = json.loads(
        subprocess.check_output(
            ["go", "mod", "download", "-json", "github.com/cometbft/cometbft@v0.39.3"],
            env=env,
            cwd=orig,
        )
    )
    check(stock["Sum"] == "h1:UegHXskZNomsijmm29nL5NkeXtnzkme6fg+q1hPQnEI=", "upstream")
    T = orig / "t/external/cometbft-v0.39.3"
    D = orig / "external/cometbft-v0.39.3"
    app = orig / "code/cometbft_integration"
    ldT = "-X github.com/cometbft/cometbft/docket.Profile=T"
    ldD = "-X github.com/cometbft/cometbft/version.TMGitCommitHash=49b82838fcca442b2445f76605c101609ed04130"
    targets = {
        "native": (Path(stock["Dir"]), "./cmd/cometbft", ldD),
        "revised": (D, "./cmd/cometbft", ldD),
        "control": (app, "./cmd/control", ""),
        "policytool": (app, "./cmd/policytool", ""),
        "A-D-app": (app, "./cmd/accuchain-app", ""),
        "T-app": (orig / "t/code/cometbft_integration", "./cmd/accuchain-app", ldT),
        "keys": (T, "./cmd/docket-keys", ldT),
        "recovery": (T, "./cmd/cometbft", ldT),
        "audit": (T, "./cmd/docket-audit", ldT),
        "sender": (T, ROOT / "code/final/sender.go", ""),
        "blocks": (T, ROOT / "code/final/blocks.go", ""),
        "bridge": (ROOT / "relay", ".", ""),
    }
    for system in platform_targets:
        d = work / system
        d.mkdir()
        files = {}
        for k, (cwd, package, ld) in targets.items():
            dst = exe(d, k)
            if system == native and k != "bridge":
                folder = (
                    "t"
                    if k in ("sender", "blocks")
                    else "t/bin"
                    if k in ("T-app", "keys", "recovery", "audit")
                    else "bin"
                )
                filename = "accuchain-app" if k in ("A-D-app", "T-app") else k
                shutil.copy2(orig / folder / (filename + ".exe"), dst)
            else:
                call(
                    [
                        "go",
                        "build",
                        "-mod=readonly",
                        "-trimpath",
                        *(["-ldflags", ld] if ld else []),
                        "-o",
                        dst,
                        package,
                    ],
                    cwd,
                    dict(env, GOOS=system.split("-")[0], GOARCH="amd64"),
                )
            files[k] = sha(dst)
        dump(d / "build.json", dict(platform=system, files=files, source=record, go=go))
        validate(work, system)
        print(system, "11 pinned programs + bridge verified", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("work", type=Path, help="new build cache, e.g. C:/dkt/build")
    p.add_argument("--existing", type=Path, help="verified output of code/final/rebuild.py")
    build(p.parse_args())
