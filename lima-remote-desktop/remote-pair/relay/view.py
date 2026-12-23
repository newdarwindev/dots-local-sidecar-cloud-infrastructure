#!/usr/bin/python3
"""Fullscreen XFCE views of the private relay, one pair per X11 login."""

import ctypes
import os
import signal
import socket
import stat
import struct
import subprocess
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
gi.require_version("Wnck", "3.0")
gi.require_version("GtkVnc", "2.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk, GtkVnc, Wnck
from profiles import CONFIG, HOSTS, dimensions, split_width, workspace_titles
from switch import session_displays

runtime = Path(os.environ["XDG_RUNTIME_DIR"])
display = ctypes.CDLL("/usr/local/libexec/strix-rdp/display.so")
display.place_window.argtypes = [ctypes.c_ulong, ctypes.c_ulong]
screen = Wnck.Screen.get_default()
connection = Gdk.Display.get_default()
if not isinstance(connection, GdkX11.X11Display):
    raise TypeError("XFCE workspace placement requires an X11 display")


def owns_session(*, local=False):
    own_display = os.environ["DISPLAY"].split(".")[0]
    try:
        return any(
            d.split(".")[0] == own_display for d in session_displays(local=local)
        )
    except (OSError, subprocess.SubprocessError):
        return False


def settle():
    connection.sync()
    time.sleep(0.15)
    while Gtk.events_pending():
        Gtk.main_iteration()
    screen.force_update()


def workspaces():
    # Query the actual WM on this display. XRDP and the seat can share a
    # systemd user manager while having independent XFCE sessions.
    screen.force_update()
    names = [w.get_name() for w in screen.get_workspaces()]
    if not names:
        raise RuntimeError("Waiting for XFCE")
    titles = workspace_titles(seat)
    missing = [t for t in titles if t not in names]
    if missing:
        screen.change_workspace_count(len(names) + len(missing))
        settle()
    # Only reorder slots we own. Keep unrelated workspaces and their contents.
    indices = [i for i, name in enumerate(names) if name in titles]
    indices.extend(range(len(names), len(names) + len(missing)))
    if len(indices) != len(titles):
        raise RuntimeError("Duplicate remote workspace titles")
    for i, title in zip(indices, titles):
        slot = screen.get_workspace(i)
        if not slot:
            raise RuntimeError("Waiting for workspace creation")
        if slot.get_name() != title:
            slot.change_name(title)
            settle()
    updated = [w.get_name() for w in screen.get_workspaces()]
    return {title: updated.index(title) for title in titles}


class View:
    def __init__(self, host, index):
        self.host = host
        self.index = index
        self.title = CONFIG[host]["title"]
        self.folder = runtime / ("strix-rdp-" + host)
        self.ready = False
        self.retry = 0
        self.view = None
        self.shell = None
        self.split = None
        win = self.win = Gtk.Window(title=self.title)
        win.set_wmclass("strix-" + host, "StrixRDP")
        win.set_decorated(False)
        win.set_focus_on_map(False)
        win.set_default_size(900, 450)
        win.connect("delete-event", lambda *a: True)
        win.connect("focus-in-event", self.focus)
        self.row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        self.left = Gtk.Box()
        self.row.pack_start(self.left, True, True, 0)
        if remote:
            self.enable_terminal()
        win.add(self.row)
        win.fullscreen()
        win.realize()
        self.xid = win.get_window().get_xid()
        connection.sync()
        display.place_window(self.xid, index)
        win.show_all()
        self.connect()

    def enable_terminal(self):
        from terminal import Shell

        self.shell = Shell(self.host)
        self.row.pack_start(self.shell.widget, True, True, 0)
        self.win.connect("size-allocate", self.resize)
        self.win.queue_resize()

    def resize(self, window, size):
        split = split_width(size.width, size.height, dimensions(self.host))
        if self.split == split:
            return
        self.split = split
        self.row.set_child_packing(self.left, not split, True, 0, Gtk.PackType.START)
        self.left.set_size_request(split or -1, -1)
        self.shell.widget.set_visible(bool(split))
        if not split and self.view:
            self.view.grab_focus()

    def focus(self, *args):
        if self.view and not (
            self.shell and self.shell.widget.is_focus() and self.split
        ):
            self.view.grab_focus()
        return False

    def credentials(self, widget, requested):
        if self.view == widget:
            password = (self.folder / "view-pass").read_text("ascii")
            widget.set_credential(GtkVnc.DisplayCredential.PASSWORD, password)

    def attached(self, widget):
        if widget is self.view:
            self.ready = True
            print(
                self.title,
                "attached on",
                os.environ["DISPLAY"],
                "workspace",
                self.index + 1,
                widget.get_width(),
                widget.get_height(),
                flush=True,
            )
            self.focus()

    def disconnected(self, widget, *args):
        if widget is self.view:
            self.ready = False
            self.retry = time.monotonic() + 2
            self.view = None
            self.left.remove(widget)
            GLib.idle_add(widget.destroy)

    def connect(self):
        endpoint = self.folder / "view"
        with socket.socket(socket.AF_UNIX) as link:
            try:
                if not endpoint.is_socket():
                    return
                if stat.S_IMODE(endpoint.stat().st_mode) != 0o600:
                    return
                link.settimeout(2)
                link.connect(str(endpoint))
                peer = link.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12)
                if struct.unpack("3i", peer)[1] != os.getuid():
                    return
                link.setblocking(True)
            except OSError:
                return
            widget = self.view = GtkVnc.Display.new()
            widget.set_shared_flag(True)
            widget.set_allow_resize(False)
            widget.set_force_size(False)
            widget.set_scaling(True)
            widget.set_keep_aspect_ratio(True)
            widget.set_pointer_grab(False)
            widget.set_keyboard_grab(False)
            widget.connect("vnc-auth-credential", self.credentials)
            widget.connect("vnc-initialized", self.attached)
            widget.connect("vnc-disconnected", self.disconnected)
            self.left.pack_start(widget, True, True, 0)
            widget.show()
            self.deadline = time.monotonic() + 15
            if not widget.open_fd(link.detach()):
                self.disconnected(widget)

    def tick(self):
        now = time.monotonic()
        self.keep_position()
        if self.shell:
            self.shell.tick()
        if self.view is None and now >= self.retry:
            self.connect()
        elif self.view and not self.ready and now > self.deadline:
            old = self.view
            old.close()
            self.disconnected(old)

    def keep_position(self):
        frame = Wnck.Window.get(self.xid)
        if frame is None:
            return
        workspace = screen.get_workspace(self.index)
        if not workspace or workspace.get_name() != self.title:
            self.index = workspaces()[self.title]
            workspace = screen.get_workspace(self.index)
        if workspace and frame.get_workspace() != workspace:
            frame.move_to_workspace(workspace)
        if not frame.is_fullscreen():
            frame.set_fullscreen(True)


class TerminalView:
    keep_position = View.keep_position

    def __init__(self, host, index, *, diagnostics=False):
        from terminal import Shell

        self.host = host
        self.index = index
        self.title = CONFIG[host]["title"] + (" Diagnostics" if diagnostics else " SSH")
        self.shell = Shell(host, seat=seat, diagnostics=diagnostics)
        win = self.win = Gtk.Window(title=self.title)
        if diagnostics:
            win.set_wmclass("strix-diagnostics-" + host, "StrixDiagnostics")
        else:
            win.set_wmclass("strix-ssh-" + host, "StrixSSH")
        css = Gtk.CssProvider()
        css.load_from_data(b"window { background-color: #10141b; }")
        win.get_style_context().add_provider(
            css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        win.set_decorated(False)
        win.set_focus_on_map(False)
        win.connect("delete-event", lambda *a: True)
        win.add(self.shell.widget)
        self.shell.widget.show()
        win.fullscreen()
        win.realize()
        self.xid = win.get_window().get_xid()
        connection.sync()
        display.place_window(self.xid, index)
        win.show_all()
        self.shell.widget.grab_focus()

    @property
    def ready(self):
        return self.shell.pid is not None

    def tick(self):
        self.keep_position()
        self.shell.tick()


def terminals(slots):
    for host in HOSTS:
        title = CONFIG[host]["title"]
        if seat:
            yield TerminalView(host, slots[title + " SSH"])
        if CONFIG[host].getboolean("codex_diagnostics", False):
            yield TerminalView(host, slots[title + " Diagnostics"], diagnostics=True)


def late_session():
    global seat
    # XFCE autostart may precede logind publishing a display.
    if owns_session():
        for view in views:
            if view.shell is None:
                view.enable_terminal()
        views.extend(terminals(workspaces()))
        return False
    if owns_session(local=True):
        seat = True
        views.extend(terminals(workspaces()))
        return False
    return time.monotonic() < session_deadline


def tick():
    try:
        screen.force_update()
        for view in views:
            view.tick()
        name = os.environ.get("NOTIFY_SOCKET")
        if name:
            with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
                message = "WATCHDOG=1\nSTATUS=" + ", ".join(
                    v.title + (" attached" if v.ready else " reconnecting")
                    for v in views
                )
                client.sendto(
                    message.encode(),
                    name.replace("@", "\0", 1) if name.startswith("@") else name,
                )
        return True
    except Exception:  # noqa: BLE001 - let systemd recover the viewer
        import traceback

        traceback.print_exc()
        Gtk.main_quit()
        return False


if __name__ == "__main__":
    remote = owns_session()
    seat = not remote and owns_session(local=True)
    slots = workspaces()
    views = [View(h, slots[CONFIG[h]["title"]]) for h in HOSTS]
    if seat or remote:
        views.extend(terminals(slots))
    else:
        session_deadline = time.monotonic() + 120
        GLib.timeout_add_seconds(5, late_session)
    for sig in (signal.SIGINT, signal.SIGTERM):
        GLib.unix_signal_add(GLib.PRIORITY_HIGH, sig, Gtk.main_quit)
    GLib.timeout_add_seconds(2, tick)
    Gtk.main()
