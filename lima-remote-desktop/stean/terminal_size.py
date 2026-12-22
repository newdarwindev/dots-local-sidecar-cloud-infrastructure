"""Apply the built-in VTE font offsets once to the managed Stean windows."""
import os
from pathlib import Path
import socket
import subprocess
import time

role = socket.gethostname().split(".")[0]
titles = {
    "left": {"Codex Agents": 1},
    "right": {"Codex Agents": 2, "STRIX OBSERVE": 1},
    "viewer": {"SSH Workbench": 3},
}[role]
terminal = Path("/opt/stean/modules/desktop/viewer/terminal.py")
monitor = Path("/opt/stean/modules/monitoring/terminal_window.py")


def managed(wid, title):
    prop = subprocess.check_output(["xprop", "-id", wid, "_NET_WM_PID"],
                                   text=True, timeout=2).strip()
    if not prop.startswith("_NET_WM_PID(CARDINAL) = "):
        return False
    process = Path("/proc") / str(int(prop.split()[-1]))
    if process.stat().st_uid != os.getuid():
        return False
    argv = (process/"cmdline").read_bytes().decode().strip("\0").split("\0")
    if not argv or Path(argv[0]).name != "python3":
        return False
    return argv[1:] == ([str(terminal)] if role == "viewer" else [str(monitor), title])


def apply():
    source = terminal.read_text()
    if not all(phrase in source for phrase in ("Gdk.KEY_minus", "Gdk.KEY_0", "term.set_font(")):
        return
    remaining = dict(titles)
    for _ in range(40):
        rows = subprocess.check_output(["wmctrl","-lGx"],text=True,timeout=2).splitlines()
        for row in rows:
            parts = row.split(None,8)
            if (len(parts)!=9 or parts[6].lower()!="xfce4-terminal.xfce4-terminal"
                    or parts[8] not in remaining or int(parts[4])<300):
                continue
            wid,title = parts[0],parts[8]
            if not managed(wid, title):
                continue
            count=remaining[title]
            def active():
                try:
                    return int(subprocess.check_output(["xdotool","getactivewindow"],
                                                       timeout=2,stderr=subprocess.DEVNULL))
                except (subprocess.SubprocessError, ValueError):
                    return None
            old=active()
            try:
                if old!=int(wid,16):
                    subprocess.run(["xdotool","windowactivate","--sync",wid],check=True,timeout=2)
                # Only use the managed viewer's documented font controls.
                for shortcut in ["ctrl+0"]+["ctrl+minus"]*count:
                    if active()!=int(wid,16) or not managed(wid,title):
                        return
                    subprocess.run(["xdotool","key","--delay","45",shortcut],
                                   check=True,timeout=2)
                    # The observer samples terminal geometry every 400 ms.
                    if title=="STRIX OBSERVE" and shortcut=="ctrl+0":
                        time.sleep(.65)
            except subprocess.SubprocessError:
                continue
            finally:
                if old and old!=int(wid,16) and active()==int(wid,16):
                    subprocess.run(["xdotool","windowactivate",str(old)],timeout=2)
            del remaining[title]
        if not remaining:
            return
        time.sleep(.4)


if __name__ == "__main__":
    apply()
