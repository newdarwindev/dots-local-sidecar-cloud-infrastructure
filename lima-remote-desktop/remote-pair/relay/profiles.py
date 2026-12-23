"""Private machine configuration, shared by the viewer and the relay."""

import re
from configparser import ConfigParser
from pathlib import Path

BASE = Path("/var/lib/strix-rdp")
CONFIG = ConfigParser(interpolation=None)
with (BASE / "targets.ini").open(encoding="utf-8") as profile:
    CONFIG.read_file(profile)
HOSTS = CONFIG.sections()
if len(HOSTS) != 2 or len({CONFIG[h]["title"] for h in HOSTS}) != 2:
    raise ValueError("Configure two desktops with different titles")
for name in HOSTS:
    entry = CONFIG[name]
    if not re.fullmatch("[a-z][a-z0-9-]{0,30}", name):
        raise ValueError("Invalid SSH alias")
    if not re.fullmatch("[a-fA-F0-9]{64}", entry["sha256"]):
        raise ValueError("Invalid RDP certificate fingerprint")
    if not entry["title"].strip() or not entry["user"].strip():
        raise ValueError("Missing title or username")
    if entry.getboolean("codex_diagnostics", False) and not entry.get("domain"):
        raise ValueError("Codex diagnostics require a Windows target")
    if (
        not 640 <= entry.getint("width", 1920) <= 8192
        or not 480 <= entry.getint("height", 1080) <= 8192
    ):
        raise ValueError("Invalid desktop size")


def dimensions(host):
    return (CONFIG[host].getint("width", 1920), CONFIG[host].getint("height", 1080))


def split_width(width, height, source):
    # Hide the SSH client if too little room is left for two useful panes.
    left = round(height * source[0] / source[1])
    return left if width - left >= 270 else 0


def workspace_titles(seat):
    labels = []
    for host in HOSTS:
        title = CONFIG[host]["title"]
        labels.append(title)
        if seat:
            labels.append(title + " SSH")
        if CONFIG[host].getboolean("codex_diagnostics", False):
            labels.append(title + " Diagnostics")
    if len(set(labels)) != len(labels):
        raise ValueError("Conflicting workspace names")
    return labels
