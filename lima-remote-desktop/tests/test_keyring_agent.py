"""Run the agent's guest-side decisions with simulated desktop services only."""
import fcntl
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest

AGENT = runpy.run_path(str(Path(__file__).resolve().parents[1] / "keyring.py"))


class AgentTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.bin = self.home / ".local/bin"
        self.bin.mkdir(parents=True)
        self.marker = self.home / "rdp-dashboard-unlocked-c1"
        self.env = dict(HOME=temp.name, PATH=f"{self.bin}:/usr/bin:/bin",
                        DAEMON="a" * 32, SCREEN_LOCKED="no")
        self.env["OWNER"] = subprocess.check_output(["id", "-un"], text=True).strip()
        self.stub("loginctl", '''
case "$*" in
    *ActiveSession*) echo c1 ;;
    *Name*) echo "$OWNER" ;;
    *Type*) echo x11 ;;
    *LockedHint*) echo "$SCREEN_LOCKED" ;;
esac
''')
        self.stub("systemctl", '''
case "$*" in
    *InvocationID*) echo "$DAEMON" ;;
    *ActiveEnterTimestamp*) echo '2026-01-01 00:00:00 UTC' ;;
esac
''')
        self.stub("busctl", '''
if [[ -e $HOME/open ]]; then echo "b false"; else echo "b true"; fi
''')
        self.stub("lima-rdp-secret-service", 'touch "$HOME/open"')

    def stub(self, name, script):
        path = self.bin / name
        path.write_text("#!/bin/bash\nset -eu\n" + script)
        path.chmod(0o700)

    def guest(self, action="SESSION_STATE", tag="", check=True):
        script = AGENT[action].replace('/run/user/$(id -u)', '$HOME')
        return subprocess.run(["bash", "-c", script, "fixture", tag], env=self.env,
                              check=check, capture_output=True, text=True, timeout=5).stdout

    def test_once_per_login_and_daemon(self):
        tag = self.guest()
        self.assertEqual(tag, "c1:" + self.env["DAEMON"])
        self.guest("UNLOCK", tag)
        self.assertEqual(self.marker.stat().st_mode & 0o777, 0o600)
        (self.home / "open").unlink()
        self.assertEqual(self.guest(), "")
        self.env["DAEMON"] = "b" * 32
        self.assertEqual(self.guest(), "c1:" + self.env["DAEMON"])
        self.guest("UNLOCK", tag, check=False)
        self.assertFalse((self.home / "open").exists())
        self.guest("UNLOCK", self.guest())
        self.assertEqual(self.marker.read_text(), self.env["DAEMON"])

    def test_wrong_owner_and_locked_screen_are_ignored(self):
        tag = self.guest()
        self.env["SCREEN_LOCKED"] = "yes"
        self.assertEqual(self.guest(), "")
        self.guest("UNLOCK", tag)
        self.assertFalse((self.home / "open").exists())
        self.env.update(SCREEN_LOCKED="no", OWNER="other-fixture-user")
        self.assertEqual(self.guest(), "")

    def test_busy_dashboard_and_unavailable_service_defer(self):
        lock = self.home / "rdp-login-dashboard/keyring.lock"
        lock.parent.mkdir()
        with lock.open("w") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            self.assertEqual(self.guest(), "")
        self.env["DAEMON"] = ""
        self.assertEqual(self.guest(), "")
        self.assertFalse(self.marker.exists())

    def test_open_collection_is_only_marked(self):
        (self.home / "open").touch()
        self.assertEqual(self.guest(), "")
        self.assertEqual(self.marker.read_text(), self.env["DAEMON"])

    def test_legacy_marker_needs_a_newer_service(self):
        self.marker.touch()
        os.utime(self.marker, (1900000000, 1900000000))
        self.assertEqual(self.guest(), "")
        os.utime(self.marker, (1, 1))
        self.assertEqual(self.guest(), "c1:" + self.env["DAEMON"])


if __name__ == "__main__":
    unittest.main()
