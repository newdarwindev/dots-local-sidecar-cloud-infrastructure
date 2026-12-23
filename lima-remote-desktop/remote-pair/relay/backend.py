#!/usr/bin/python3
"""Own one independent FreeRDP session, shared locally by the user's X displays."""

import ctypes
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess as sp
import sys
import time
from gi.repository import GLib
from profiles import BASE, CONFIG, HOSTS, dimensions

host = sys.argv[1]
profile = CONFIG[host]
title, user, pin = profile["title"], profile["user"], profile["sha256"]
runtime = Path(os.environ["RUNTIME_DIRECTORY"])
sock = runtime / "rdp"
secret = Path(os.environ["CREDENTIALS_DIRECTORY"]) / (host + "-rdp")
display = ctypes.CDLL("/usr/local/libexec/strix-rdp/display.so")
display.check_child.argtypes = [ctypes.c_ulong] + [ctypes.c_int] * 3
display.check_child.restype = ctypes.c_int
clock = time.monotonic
loop = GLib.MainLoop()
WIDTH, HEIGHT = dimensions(host)


def notify(message):
    name = os.environ.get("NOTIFY_SOCKET")
    if name:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.sendto(
                message.encode(),
                name.replace("@", "\0", 1) if name.startswith("@") else name,
            )


def status(text):
    print(title, text, flush=True)
    notify("STATUS=" + text)


def stop_process(proc):
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except sp.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=2)


def event_progress(pid):
    # Linux does not count X11 recvmsg() in /proc/PID/io syscr. A synthetic
    # Expose wakes the X event thread even on a hidden workspace.
    try:
        return {
            p.parent.name: int(p.read_text().split()[2])
            for p in Path(f"/proc/{pid}/task").glob("*/schedstat")
        }
    except (OSError, ValueError, IndexError):
        return None


def suspended(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[0] in (
            "T",
            "t",
            "Z",
        )
    except OSError:
        return True


def private_display():
    """No TCP listener. Only the Unix account running this unit can attach."""
    auth = runtime / "Xauthority"
    auth.write_bytes(b"")
    password = secrets.token_urlsafe(6).encode("ascii")
    (runtime / "view-pass").write_bytes(password)
    with (runtime / "view-auth").open("wb") as f:
        sp.run(
            ["/usr/bin/tightvncpasswd", "-f"],
            input=password + b"\n",
            stdout=f,
            check=True,
            timeout=5,
        )
    endpoint = runtime / "view"
    endpoint.unlink(missing_ok=True)
    # Allocate disjoint display numbers, declining to reuse an existing X display.
    number = next(
        n
        for n in range(140 + HOSTS.index(host), 240, 2)
        if not Path(f"/tmp/.X11-unix/X{n}").exists()
        and not Path(f"/tmp/.X{n}-lock").exists()
    )
    name = f":{number}"
    os.environ.update(DISPLAY=name, XAUTHORITY=str(auth))
    sp.run(
        ["/usr/bin/xauth", "-f", str(auth), "source", "-"],
        input=f"add {name} . {secrets.token_hex(16)}\n".encode(),
        check=True,
        timeout=5,
    )
    server = sp.Popen(
        [
            "/usr/bin/Xtigervnc",
            name,
            "-geometry",
            f"{WIDTH}x{HEIGHT}",
            "-depth",
            "24",
            "-auth",
            str(auth),
            "-nolisten",
            "tcp",
            "-noreset",
            "-rfbport",
            "-1",
            "-rfbunixpath",
            str(endpoint),
            "-rfbunixmode",
            "0600",
            "-SecurityTypes",
            "VncAuth",
            "-PasswordFile",
            str(runtime / "view-auth"),
            "-AlwaysShared",
            "1",
            "-AcceptSetDesktopSize",
            "0",
            "-AcceptCutText",
            "0",
            "-SendCutText",
            "0",
            "-FrameRate",
            "30",
            "-desktop",
            title,
            "-Log",
            "*:stderr:10",
        ],
        stdin=sp.DEVNULL,
    )
    try:
        for _ in range(100):
            if server.poll() is not None:
                break
            if (
                endpoint.is_socket()
                and sp.run(
                    ["/usr/bin/xset", "q"],
                    stdout=sp.DEVNULL,
                    stderr=sp.DEVNULL,
                    timeout=3,
                ).returncode
                == 0
            ):
                endpoint.chmod(0o600)
                display.desktop_root.restype = ctypes.c_ulong
                root = display.desktop_root()
                if root:
                    return server, root
            time.sleep(0.1)
        raise RuntimeError("Private display unavailable")
    except BaseException:
        stop_process(server)
        raise


class Desktop:
    def __init__(self):
        self.server, self.xid = private_display()
        self.tunnel = self.client = None
        self.streak = 0
        self.last_probe = 0
        self.probe_count = None
        self.missed = 0
        self.missing_since = self.ready_since = None
        self.wait_until = 0
        self.stopped = False

    def child(self, probe):
        return display.check_child(self.xid, WIDTH, HEIGHT, int(probe))

    def cleanup(self):
        stop_process(self.client)
        stop_process(self.tunnel)
        self.client = self.tunnel = None
        self.missing_since = self.ready_since = self.probe_count = None
        self.missed = self.last_probe = 0
        sock.unlink(missing_ok=True)

    def retry_later(self, reason, auth=False):
        self.cleanup()
        self.streak = min(6, self.streak + 1)
        delay = min(90, 3 * 2 ** (self.streak - 1))
        if auth:
            # A changed password needs manual re-enrollment. Avoid account lockout.
            self.stopped = True
            status(
                "Authentication rejected. Re-enroll the credential, then restart the unit."
            )
            return
        self.wait_until = clock() + delay
        status(f"{reason}. Retrying in {delay}s")

    def connect(self):
        sock.unlink(missing_ok=True)
        self.started = clock()
        self.tunnel = sp.Popen(
            [
                "/usr/bin/ssh",
                "-F",
                str(BASE / "ssh/config"),
                "-NT",
                "-L",
                f"{sock}:127.0.0.1:3389",
                host,
            ],
            stdin=sp.DEVNULL,
        )
        status("Connecting via private SSH tunnel")

    def launch(self):
        w, h = WIDTH, HEIGHT
        args = [
            "/usr/bin/xfreerdp3",
            "/v:" + str(sock),
            "/u:" + user,
            "/from-stdin:force",
            "/sec:nla",
            "/cert:deny,fingerprint:sha256:" + pin,
            "/t:" + title,
            "/wm-class:Strix-" + host,
            "/parent-window:" + str(self.xid),
            f"/size:{w}x{h}",
            f"/smart-sizing:{w}x{h}",
            "-decorations",
            "-grab-keyboard",
            "-grab-mouse",
            "-toggle-fullscreen",
            "-clipboard",
            "-auto-reconnect",
            "-multitransport",
            "+heartbeat",
            "/timeout:12000",
            "/log-level:ERROR",
        ]
        if profile.get("domain"):
            args.append("/d:" + profile["domain"])
        state = BASE / "client" / host
        state.mkdir(exist_ok=True, mode=0o700)
        env = dict(
            os.environ,
            XDG_CONFIG_HOME=str(state),
            XDG_CACHE_HOME=str(state / "cache"),
            XDG_DATA_HOME=str(state / "data"),
        )
        for key in (
            "CREDENTIALS_DIRECTORY",
            "NOTIFY_SOCKET",
            "WATCHDOG_USEC",
            "WATCHDOG_PID",
            "http_proxy",
            "https_proxy",
            "all_proxy",
            "HTTP_PROXY",
            "HTTPS_PROXY",
            "ALL_PROXY",
        ):
            env.pop(key, None)
        self.client = sp.Popen(
            args, stdin=sp.PIPE, stdout=sp.DEVNULL, stderr=sp.PIPE, env=env
        )
        os.set_blocking(self.client.stderr.fileno(), False)
        self.client.stdin.write(secret.read_bytes() + b"\n")
        self.client.stdin.close()
        self.auth_error = False
        self.last_error = ""
        self.started = clock()
        status("Starting shared desktop")

    def diagnostics(self):
        data = self.client.stderr.read(65536) or b""
        for line in data.decode("utf-8", "replace").splitlines():
            if (
                "ERRCONNECT_LOGON_FAILURE" in line
                or "STATUS_LOGON_FAILURE" in line
                or "STATUS_ACCOUNT_LOCKED_OUT" in line
                or "ERRCONNECT_AUTHENTICATION_FAILED" in line
            ):
                self.auth_error = True
            if "ERRCONNECT_" in line:
                self.last_error = (
                    "ERRCONNECT_" + line.split("ERRCONNECT_")[-1].split(" ")[0][:50]
                )

    def advance(self):
        now = clock()
        if self.server.poll() is not None or suspended(self.server.pid):
            raise RuntimeError("Private display stopped")
        if self.stopped or now < self.wait_until:
            return
        if self.tunnel is None:
            return self.connect()
        if self.tunnel.poll() is not None:
            return self.retry_later("SSH disconnected")
        if suspended(self.tunnel.pid):
            return self.retry_later("SSH process suspended")
        if not self.client:
            if sock.is_socket():
                return self.launch()
            if now - self.started > 20:
                self.retry_later("SSH startup timeout")
            return
        self.diagnostics()
        if self.client.poll() is not None:
            self.diagnostics()
            return self.retry_later(
                self.last_error or f"Client exited ({self.client.returncode})",
                self.auth_error,
            )
        if suspended(self.client.pid):
            return self.retry_later("FreeRDP process suspended")
        probe = now - self.last_probe >= 10
        sample = event_progress(self.client.pid) if probe else None
        child = self.child(probe)
        if child < 1:
            if self.missing_since is None:
                self.missing_since = now
            if now - self.missing_since > (7 if self.ready_since else 60):
                self.retry_later("RDP window unavailable", self.auth_error)
            return
        self.missing_since = None
        if self.ready_since is None:
            self.ready_since = now
            status(f"Connected (client {self.client.pid})")
        if now - self.ready_since > 45:
            self.streak = 0
        if probe:
            if now - self.ready_since > 90 and sample and sample == self.probe_count:
                self.missed += 1
            else:
                self.missed = 0
            self.last_probe = now
            self.probe_count = sample
            if self.missed >= 3:
                self.retry_later("FreeRDP did not respond to three repaint requests")

    def tick(self):
        try:
            self.advance()
            notify("WATCHDOG=1")
        except Exception as e:
            status("Supervisor error " + type(e).__name__ + " " + str(e)[:160])
            loop.quit()
            return False
        return True

    def run(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, loop.quit)
        GLib.timeout_add(1000, self.tick)
        notify("READY=1\nSTATUS=Fullscreen desktop ready")
        try:
            loop.run()
        finally:
            self.cleanup()
            stop_process(self.server)


if __name__ == "__main__":
    Desktop().run()
