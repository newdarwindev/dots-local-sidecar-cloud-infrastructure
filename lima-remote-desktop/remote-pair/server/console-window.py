#!/usr/bin/python3
"""Keep a borderless tmux client on an appended, named GNOME workspace."""

import json
import subprocess as sp
import time
from contextlib import closing
from pathlib import Path

from gi.repository import Gio
from Xlib import Xatom, display

TITLE = "Strix console"
CLASS = "remote-pair-console"
HOME = Path.home()
WM = Gio.Settings.new("org.gnome.desktop.wm.preferences")
MUTTER = Gio.Settings.new("org.gnome.mutter")


def read(*args):
    return sp.check_output(args, text=True, timeout=6).splitlines()


def workspace_count():
    # At a fresh Wayland login, Mutter can publish the count long before
    # _NET_CURRENT_DESKTOP exists. wmctrl -d requires both and exits early.
    with closing(display.Display()) as connection:
        count = connection.screen().root.get_full_property(
            connection.intern_atom("_NET_NUMBER_OF_DESKTOPS"), Xatom.CARDINAL
        )
    if not count or count.format != 32 or len(count.value) != 1 or count.value[0] < 1:
        raise RuntimeError("Waiting for GNOME Shell")
    return count.value[0]


def workspace():
    current = workspace_count()
    names = list(WM.get_strv("workspace-names"))
    dynamic = MUTTER.get_boolean("dynamic-workspaces")
    count = WM.get_int("num-workspaces")
    if dynamic or TITLE not in names:
        backup = HOME / ".local/state/remote-pair/workspaces.json"
        backup.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        if not backup.exists():
            with backup.open("x") as out:
                json.dump({"dynamic": dynamic, "count": count, "names": names}, out)
    if TITLE not in names:
        names.extend([""] * max(0, current - len(names)))
        names.append(TITLE)
        WM.set_strv("workspace-names", names)
    target = names.index(TITLE)
    desired = max(current, target + 1, 0 if dynamic else count)
    if count != desired:
        WM.set_int("num-workspaces", desired)
    if dynamic:
        MUTTER.set_boolean("dynamic-workspaces", False)
    Gio.Settings.sync()
    # Some GNOME releases only publish names at Xwayland startup. Mirror
    # the appended name without overwriting unrelated X desktop names.
    with closing(display.Display()) as connection:
        root = connection.screen().root
        key = connection.intern_atom("_NET_DESKTOP_NAMES")
        utf8 = connection.intern_atom("UTF8_STRING")
        value = root.get_full_property(key, utf8)
        previous = value.value.decode("utf8").rstrip("\0").split("\0") if value else []
        if previous == names[: len(previous)] and previous != names:
            root.change_property(key, utf8, 8, ("\0".join(names) + "\0").encode("utf8"))
            connection.sync()
    return target


def main():
    target = workspace()
    child = sp.Popen(
        [
            "/usr/bin/kitty",
            "--config",
            "NONE",
            "-o",
            "linux_display_server=x11",
            "--class",
            CLASS,
            "--name",
            CLASS,
            "--title",
            TITLE,
            "-o",
            "hide_window_decorations=yes",
            "-o",
            "font_size=8.5",
            "-o",
            "background=#10141b",
            "-o",
            "foreground=#e0e7ef",
            "-o",
            "confirm_os_window_close=0",
            "-o",
            "enable_audio_bell=no",
            str(HOME / ".local/libexec/paired-console"),
        ]
    )
    try:
        absent = 0
        while child.poll() is None:
            rows = [line.split(None, 5) for line in read("wmctrl", "-lpx")]
            match = next(
                (
                    r
                    for r in rows
                    if len(r) >= 4 and r[2] == str(child.pid) and CLASS in r[3].lower()
                ),
                None,
            )
            if match is None:
                absent += 1
                if absent > 35:
                    raise RuntimeError("The console client did not map")
                time.sleep(0.4)
                continue
            absent = 0
            xid, desktop = match[:2]
            if int(desktop) != target:
                target = workspace()
                read("wmctrl", "-ir", xid, "-t", str(target))
            if "FULLSCREEN" not in " ".join(read("xprop", "-id", xid, "_NET_WM_STATE")):
                read("wmctrl", "-ir", xid, "-b", "add,fullscreen")
            time.sleep(4)
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)


if __name__ == "__main__":
    main()
