#!/usr/bin/python3
"""Run an SSH client inside a named tmux independent of every GTK window."""

import os
import re
import signal
import subprocess as sp
import sys
import time
from pathlib import Path

from profiles import BASE, CONFIG


def endpoint(host):
    return Path(os.environ["XDG_RUNTIME_DIR"]) / ("strix-terminal-" + host) / "tmux"


def mux_command(host, *, server=False):
    mode = "-D" if server else "-N"
    return ["/usr/bin/tmux", mode, "-f", "/dev/null", "-S", str(endpoint(host))]


def attachment(host, *, seat=False):
    # Let the narrow SSH client set the shared grid while both are attached.
    flags = ["-f", "ignore-size"] if seat else []
    return [*mux_command(host), "attach-session", *flags, "-t", "=ssh-" + host]


def ssh_command(host, *, diagnostics=False):
    target = CONFIG[host]
    if diagnostics:
        if not target.get("domain") or not target.getboolean(
            "codex_diagnostics", False
        ):
            raise ValueError("Diagnostics require an enabled Windows target")
        command = r'python -IBu "$env:LOCALAPPDATA\RemotePair\CodexDiagnostics.py"'
    elif target.get("domain"):
        session = target.get("console", host + "-console")
        if not re.fullmatch("[a-z0-9][a-z0-9-]{0,62}", session):
            raise ValueError("Invalid console session")
        command = "tmux.exe attach-session -t " + session
    else:
        command = 'exec "$HOME/.local/libexec/paired-console"'
    return [
        "/usr/bin/ssh",
        "-F",
        str(BASE / "ssh/shell_config"),
        "-o",
        "LogLevel=ERROR",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ForwardAgent=no",
        "-o",
        "ClearAllForwardings=yes",
        "-o",
        "ServerAliveInterval=10",
        "-o",
        "ServerAliveCountMax=3",
        "-o",
        "ConnectTimeout=10",
        "-T" if diagnostics else "-tt",
        host,
        command,
    ]


def stopped(pid):
    try:
        state = Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0]
        return state in ("T", "t")
    except FileNotFoundError:
        return False


def connect(host):
    failures = 0
    command = ssh_command(host)
    while True:
        start = time.monotonic()
        child = sp.Popen(command, env=dict(os.environ, TERM="xterm-256color"))
        while child.poll() is None:
            if stopped(child.pid):
                child.terminate()
                child.send_signal(signal.SIGCONT)
                try:
                    child.wait(timeout=4)
                except sp.TimeoutExpired:
                    child.kill()
                    child.wait()
                break
            time.sleep(1)
        if time.monotonic() - start > 45:
            failures = 0
        failures = min(6, failures + 1)
        delay = min(60, 2**failures)
        print(
            f"\033[?1049l\033[0m\033[2J\033[H{host} disconnected. Retrying in {delay}s.",
            flush=True,
        )
        time.sleep(delay)


def supervise(host):
    # Run the server in the foreground so systemd owns it, even when its
    # last local viewer detaches. Never join the user's default tmux server.
    session = "ssh-" + host
    mux = mux_command(host)
    server = sp.Popen(mux_command(host, server=True))
    try:
        for _ in range(60):
            if server.poll() is not None:
                raise RuntimeError("tmux exited")
            if endpoint(host).is_socket():
                break
            time.sleep(0.1)
        sp.run(
            [
                *mux,
                "new-session",
                "-d",
                "-s",
                session,
                "-n",
                host,
                "-x",
                "118",
                "-y",
                "42",
                "/usr/bin/python3",
                "-B",
                str(Path(__file__).resolve()),
                host,
                "connect",
                ";",
                "set-option",
                "-t",
                session,
                "status",
                "off",
                ";",
                "set-option",
                "-t",
                session,
                "prefix",
                "C-a",
                ";",
                "set-option",
                "-gw",
                "fill-character",
                " ",
                ";",
                "bind-key",
                "C-a",
                "send-prefix",
            ],
            timeout=10,
            check=True,
        )
        while server.poll() is None:
            worker = sp.check_output(
                [*mux, "display-message", "-p", "-t", session, "#{pane_pid}"],
                text=True,
                timeout=5,
            ).strip()
            if not worker or stopped(int(worker)):
                raise RuntimeError("Console worker unavailable")
            time.sleep(3)
    finally:
        if server.poll() is None:
            server.terminate()
            server.send_signal(signal.SIGCONT)
            try:
                server.wait(timeout=3)
            except sp.TimeoutExpired:
                server.kill()
                server.wait()


if __name__ == "__main__":
    alias = sys.argv[1]
    if alias not in CONFIG:
        raise SystemExit("Unknown target")
    if sys.argv[2:] == ["connect"]:
        connect(alias)
    else:
        supervise(alias)
