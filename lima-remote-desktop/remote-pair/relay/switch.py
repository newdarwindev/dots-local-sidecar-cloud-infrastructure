#!/usr/bin/python3
"""Change only the owning user's incoming XRDP display."""

import os
import re
import subprocess
import sys

from profiles import CONFIG, HOSTS


def read(*args):
    return subprocess.check_output(args, text=True, timeout=5).strip()


def session_displays(*, local=False):
    matches = []
    for row in read(
        "loginctl", "list-sessions", "--no-legend", "--no-pager"
    ).splitlines():
        fields = row.split()
        if len(fields) < 2 or fields[1] != str(os.getuid()):
            continue
        try:
            meta = dict(
                line.split("=", 1)
                for line in read(
                    "loginctl",
                    "show-session",
                    fields[0],
                    "-p",
                    "Service",
                    "-p",
                    "Display",
                    "-p",
                    "Remote",
                    "-p",
                    "Seat",
                    "-p",
                    "State",
                    "-p",
                    "Type",
                ).splitlines()
            )
        except subprocess.SubprocessError:
            continue
        if meta.get("Type") != "x11" or meta.get("State") not in ("active", "online"):
            continue
        display = meta.get("Display", "")
        if local:
            if (
                meta.get("Remote") == "no"
                and meta.get("Seat")
                and re.fullmatch(r":[0-9]+(?:\.0)?", display)
            ):
                matches.append(display)
        elif (
            meta.get("Service") == "xrdp-sesman"
            and meta.get("Remote") == "yes"
            and re.fullmatch(r":[1-9][0-9]*(?:\.0)?", display)
        ):
            matches.append(display)
    return matches


def incoming():
    matches = session_displays()
    if len(matches) != 1:
        raise SystemExit("Expected exactly one incoming XRDP display")
    return matches[0]


if __name__ == "__main__":
    os.environ["DISPLAY"] = incoming()
    choice = sys.argv[1]
    rows = read("wmctrl", "-d").splitlines()
    if choice == "list":
        print("\n".join(rows))
        sys.exit()
    diagnostics = {
        h + "-diagnostics": CONFIG[h]["title"] + " Diagnostics"
        for h in HOSTS
        if CONFIG[h].getboolean("codex_diagnostics", False)
    }
    if choice in HOSTS or choice in diagnostics:
        title = CONFIG[choice]["title"] if choice in HOSTS else diagnostics[choice]
        indices = [r.split()[0] for r in rows if r.split(None, 9)[-1] == title]
    else:
        indices = [r.split()[0] for r in rows if str(int(r.split()[0]) + 1) == choice]
    if len(indices) != 1:
        raise SystemExit("Unknown workspace. Use strix-rdp list.")
    read("wmctrl", "-s", indices[0])
