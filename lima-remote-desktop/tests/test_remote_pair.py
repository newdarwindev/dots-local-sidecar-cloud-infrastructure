"""Offline checks. No real SSH, Keychain, GTK or systemd calls."""

import importlib.util
import os
import subprocess
import sys
from configparser import ConfigParser
from io import StringIO
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import Mock, patch

PAIR = Path(__file__).resolve().parents[1] / "remote-pair"
SAMPLE = (
    (PAIR / "targets.example.ini")
    .read_text()
    .replace("REPLACE_WITH_VERIFIED_RDP_SHA256_HEX", "a" * 64)
)


def load(name, folder="relay", *, sample=SAMPLE, **modules):
    spec = importlib.util.spec_from_file_location(name, PAIR / folder / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    with (
        patch.dict(sys.modules, modules),
        patch.object(Path, "open", return_value=StringIO(sample)),
    ):
        spec.loader.exec_module(module)
    return module


class RemotePairTests(TestCase):
    def setUp(self):
        self.profiles = load("profiles")

    def test_aspect_and_narrow_fallback(self):
        p = self.profiles
        self.assertEqual(p.split_width(1614, 510, p.dimensions("workstation")), 907)
        self.assertEqual(p.split_width(1614, 510, p.dimensions("handheld")), 816)
        self.assertEqual(p.split_width(1920, 1080, (1920, 1080)), 0)
        self.assertEqual(p.split_width(1085, 510, (1280, 800)), 0)
        self.assertEqual(p.split_width(1086, 510, (1280, 800)), 816)

    def test_local_pairs_and_remote_order(self):
        self.assertEqual(
            self.profiles.workspace_titles(True),
            ["Windows", "Windows SSH", "GNOME", "GNOME SSH"],
        )
        self.assertEqual(self.profiles.workspace_titles(False), ["Windows", "GNOME"])

    def test_reject_invalid_addresses_and_dimensions(self):
        for old, new in [
            ("workstation", "-bad"),
            ("a" * 64, "abc"),
            ("1920", "0"),
            ("800", "99999"),
            ("GNOME", "Windows"),
        ]:
            with self.subTest(new=new), self.assertRaises(ValueError):
                load("profiles", sample=SAMPLE.replace(old, new))

    def test_separate_displays_and_multiple_incoming_logins(self):
        switch = load("switch", profiles=self.profiles)
        data = {
            "a": "Service=lightdm\nSeat=seat0\nRemote=no\nDisplay=:0",
            "b": "Service=xrdp-sesman\nSeat=\nRemote=yes\nDisplay=:10.0",
            "c": "Service=sshd\nRemote=yes\nDisplay=:33",
            "d": "Service=xrdp-sesman\nRemote=yes\nDisplay=:0",
            "e": "Service=xrdp-sesman\nRemote=yes\nDisplay=:14",
            "f": "Service=xrdp-sesman\nRemote=yes\nDisplay=:15",
            "g": "Service=lightdm\nRemote=no\nDisplay=:20",
        }

        def read(*args):
            if args[1] == "list-sessions":
                own = "\n".join(f"{sid} {os.getuid()} example" for sid in data)
                return own + f"\nother {os.getuid() + 1} unrelated"
            if args[2] == "e":
                raise subprocess.CalledProcessError(1, "loginctl")
            state = "closing" if args[2] == "f" else "active"
            return data[args[2]] + f"\nType=x11\nState={state}"

        switch.read = read
        self.assertEqual(switch.session_displays(local=True), [":0"])
        self.assertEqual(switch.incoming(), ":10.0")
        data["h"] = data["b"].replace(":10.0", ":16")
        with self.assertRaises(SystemExit):
            switch.incoming()
        del data["h"], data["b"]
        with self.assertRaises(SystemExit):
            switch.incoming()

    def test_both_viewers_share_one_persistent_socket(self):
        console = load("console", profiles=self.profiles)
        with patch.dict(os.environ, XDG_RUNTIME_DIR="/synthetic"):
            side = console.attachment("handheld")
            local = console.attachment("handheld", seat=True)
            self.assertEqual(local[:6], side[:6])
            self.assertEqual(local[-1], "=ssh-handheld")
            self.assertIn("ignore-size", local)
            self.assertNotIn("ignore-size", side)
            self.assertNotEqual(
                console.endpoint("handheld"), console.endpoint("workstation")
            )

    def test_console_needs_only_the_workspace_count_at_login(self):
        xlib = Mock()
        connection = xlib.display.Display.return_value
        connection.intern_atom.side_effect = lambda name: name
        query = connection.screen.return_value.root.get_full_property
        query.return_value = Mock(format=32, value=[3])
        console = load(
            "console-window", "server", **{"gi.repository": Mock(), "Xlib": xlib}
        )
        with patch.object(
            console, "read", side_effect=AssertionError("unexpected wmctrl call")
        ):
            self.assertEqual(console.workspace_count(), 3)
        query.assert_called_once_with("_NET_NUMBER_OF_DESKTOPS", xlib.Xatom.CARDINAL)
        connection.close.assert_called_once()
        for reply in [
            None,
            Mock(format=8, value=[3]),
            Mock(format=32, value=[]),
            Mock(format=32, value=[0]),
            Mock(format=32, value=[3, 4]),
        ]:
            query.return_value = reply
            with self.assertRaisesRegex(RuntimeError, "Waiting for GNOME Shell"):
                console.workspace_count()

    def test_scoped_terminal_connections(self):
        console = load("console", profiles=self.profiles)
        for host in self.profiles.HOSTS:
            command = console.ssh_command(host)
            self.assertIn("StrictHostKeyChecking=yes", command)
            self.assertIn("ClearAllForwardings=yes", command)
            self.assertIn("ForwardAgent=no", command)
            self.assertIn("BatchMode=yes", command)
            self.assertEqual(command[-2], host)
        self.assertIn("workstation-console", console.ssh_command("workstation")[-1])
        self.assertIn("paired-console", console.ssh_command("handheld")[-1])
        self.profiles.CONFIG["workstation"]["console"] = "invalid name"
        with self.assertRaises(ValueError):
            console.ssh_command("workstation")

    def test_mac_constants_are_literal_only(self):
        build = load("build", "mac")
        cfg = ConfigParser()
        cfg.read_string(SAMPLE)
        self.assertIn(
            'let domain = "WORKSTATION"',
            build.profile("workstation", cfg["workstation"]),
        )
        for name in ["title", "domain", "user", "sha256"]:
            with self.subTest(name=name), self.assertRaises(ValueError):
                build.profile("workstation", {**cfg["workstation"], name: '"\\(foo)'})

    def test_codex_uses_existing_permissions(self):
        for filename in ("Agent.ps1", "paired-console"):
            text = (PAIR / "server" / filename).read_text()
            self.assertIn("codex", text)
            for override in [
                "--sandbox",
                "--ask-for-approval",
                "--dangerously",
                "approval_policy",
            ]:
                self.assertNotIn(override, text)


if __name__ == "__main__":
    main()
