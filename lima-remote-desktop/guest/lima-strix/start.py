"""Attach to the single Strix XRDP session, leaving the physical display alone."""

import hashlib
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

RUNTIME = Path(os.environ["XDG_RUNTIME_DIR"])
SOURCE = Path(__file__).resolve().parent
ROOT = RUNTIME / "lima-strix"


def read(*args):
    return subprocess.check_output(args, text=True, timeout=4)


def session():
    targets = []
    for row in read("loginctl", "list-sessions", "--no-legend", "--no-pager").splitlines():
        fields = row.split()
        if len(fields) < 2 or fields[1] != str(os.getuid()):
            continue
        sid = fields[0]
        if not re.fullmatch(r"[a-zA-Z0-9]+", sid):
            continue
        try:
            info = read("loginctl", "show-session", sid, "-p", "Service", "-p",
                        "Display", "-p", "State", "-p", "Type", "-p", "Remote")
        except subprocess.CalledProcessError:
            continue  # A short-lived SSH login may already have closed.
        meta = dict(line.split("=", 1) for line in info.splitlines() if "=" in line)
        display = meta.get("Display", "")
        if (meta.get("Service") == "xrdp-sesman" and meta.get("Remote") == "yes"
                and meta.get("Type") == "x11" and meta.get("State") in ("active", "online")
                and re.fullmatch(r":[1-9][0-9]*(?:\.0)?", display)):
            targets.append((sid, display))
    return targets[0] if len(targets) == 1 else None


def main():
    expected, owner = sys.argv[1:]
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", owner):
        raise SystemExit("Invalid dashboard owner")
    if socket.gethostname().split(".")[0] != expected or RUNTIME.stat().st_uid != os.getuid():
        raise SystemExit("Not the Strix user runtime")
    for _ in range(15):
        target = session()
        if target:
            break
        time.sleep(2)
    else:
        raise SystemExit("No unique Strix XRDP desktop yet")
    sid, display = target
    # The optional workspace pair is installed on the host. A reconnect may
    # reuse an existing dashboard, so attach these views before the fast path.
    pair = Path("/usr/local/libexec/strix-rdp/start")
    if os.access(pair, os.X_OK):
        try:
            subprocess.run([str(pair)], env=dict(os.environ, DISPLAY=display),
                           timeout=12, check=True)
        except (OSError, subprocess.SubprocessError):
            print("Remote workspace pair unavailable", file=sys.stderr)
    unit = f"lima-stean-{sid}.service"
    ROOT.mkdir(mode=0o700, exist_ok=True)
    files = ["desktop.py", "repos.lua"]
    version = hashlib.sha256(owner.encode() + b"".join((SOURCE / f).read_bytes() for f in files)).hexdigest()
    receipt = ROOT / f"version-{sid}"
    ctl = ["systemctl", "--user"]
    state = read(*ctl, "show", unit, "-p", "ActiveState", "--value").strip()
    if state in ("active", "activating", "reloading", "deactivating", "failed"):
        if (state=="active" and receipt.is_file() and receipt.read_text() == version
                and all((ROOT / f).is_file() and (ROOT / f).read_bytes() == (SOURCE / f).read_bytes()
                        for f in files)):
            return
        subprocess.run([*ctl, "stop", unit], check=True, timeout=8)
    for name in files:
        (SOURCE / name).replace(ROOT / name)
    subprocess.run([
        "systemd-run", "--user", "--quiet", "--collect", "--unit=" + unit,
        "--property=Restart=on-failure", "--property=RestartSec=4",
        "--property=TimeoutStopSec=4", "--working-directory=" + str(ROOT),
        "--setenv=LIMA_STEAN_OWNER=" + owner,
        "--setenv=DISPLAY=" + display, "--setenv=GDK_BACKEND=x11",
        "--setenv=XDG_SESSION_ID=" + sid, "--setenv=PYTHONDONTWRITEBYTECODE=1",
        "/usr/bin/python3", "-I", str(ROOT / "desktop.py"), sid, display,
    ], check=True, timeout=8)
    receipt.write_text(version)


if __name__ == "__main__":
    main()
