"""Offline checks for private logs, SSH exit behavior and desktop configuration."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

GUEST = Path(__file__).resolve().parents[1] / "guest"


class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.bin = self.root / ".local/bin"
        self.bin.mkdir(parents=True)
        self.config = self.root / ".config/lima-remote-desktop"
        self.config.mkdir(parents=True)
        self.env = dict(HOME=temp.name, PATH=f"{self.bin}:/usr/bin:/bin",
                        XDG_RUNTIME_DIR=temp.name, TMUX_PANE="%0", LANG="C.UTF-8")

    def stub(self, name, body):
        path = self.bin / name
        path.write_text("#!/bin/bash\nset -eu\n" + body)
        path.chmod(0o700)

    def run_guest(self, name, *args, data=b""):
        return subprocess.run(["bash" if name.endswith(".sh") else "python3",
                               GUEST / name, *args], env=self.env, timeout=5,
                              input=data, capture_output=True)

    def test_log_rotates_during_stream_and_after_restart(self):
        limit = 1024 * 1024
        path = self.root / "tile.log"
        previous = self.root / "tile.log.1"
        for data in (b"a" * (2 * limit) + b"b", b"c" * limit):
            self.run_guest("bounded-log.py", path, data=data).check_returncode()
        self.assertEqual(previous.read_bytes(), b"b" + b"c" * (limit - 1))
        self.assertEqual(path.read_bytes(), b"c")
        for log in (path, previous):
            self.assertEqual(log.stat().st_mode & 0o777, 0o600)

    def test_ssh_retries_transport_failure_only(self):
        self.stub("tmux", 'echo "$*" >>"$HOME/tmux.calls"')
        self.stub("sleep", '[[ $1 == 10 ]]')
        self.stub("ssh", '''
if [[ $1 == -G ]]; then echo "user demo"; echo "hostname demo.test"; exit; fi
[[ " $* " == *" StrictHostKeyChecking=yes "* ]] || exit 3
if [[ ! -f $HOME/retry ]]; then touch "$HOME/retry"; exit 255; fi
exit 7
''')
        result = self.run_guest("remote-ssh-session.sh", "rdp-left")
        self.assertEqual(result.returncode, 7)
        self.assertEqual(result.stdout.count(b"Retrying"), 1)
        calls = (self.root / "tmux.calls").read_text()
        self.assertIn("demo@demo.test", calls)
        self.assertEqual(calls.count("@remote_retry 1"), 1)
        self.assertEqual(calls.count("@remote_retry 0"), 2)

    def test_invalid_alias_stops_before_tmux(self):
        (self.config / "ssh-metrics.conf").write_text("SSH_LEFT_TARGET='-bad'\n")
        self.stub("tmux", 'touch "$HOME/called"')
        result = self.run_guest("remote-workspace.sh", "--panes-only")
        self.assertEqual(result.returncode, 2)
        self.assertFalse((self.root / "called").exists())

    def test_missing_or_invalid_config_never_connects(self):
        self.stub("rdp-dashboard-status", 'echo "$1" >"$HOME/reason"')
        self.stub("sleep", "/bin/sleep 0.2")
        for command in ("busctl", "secret-tool", "xfreerdp", "ssh"):
            self.stub(command, 'touch "$HOME/called"; exit 1')
        for reason in ("missing", "invalid"):
            if reason == "invalid":
                (self.config / "targets.env").write_text("LEFT_CERT_SHA256=invalid\n")
            result = self.run_guest("rdp-login-dashboard.sh")
            self.assertEqual(result.returncode, 1)
            self.assertEqual((self.root / "reason").read_text().strip(), reason)
            self.assertFalse((self.root / "called").exists())


if __name__ == "__main__":
    unittest.main()
