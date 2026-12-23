"""The wide and physical VTE clients share one persistent SSH connection."""

import os
from pathlib import Path
import signal
import subprocess
import time

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Vte", "2.91")
from gi.repository import Gdk, GLib, Pango, Vte
from console import attachment, endpoint, mux_command


def color(value):
    parsed = Gdk.RGBA()
    parsed.parse(value)
    return parsed


class Shell:
    def __init__(self, host, *, seat=False):
        self.host = host
        self.seat = seat
        self.grid = None
        self.probe = 0
        self.widget = term = Vte.Terminal()
        term.set_font(Pango.FontDescription.from_string("DejaVu Sans Mono 7"))
        term.set_color_background(color("#10141b"))
        term.set_color_foreground(color("#e0e7ef"))
        term.set_color_cursor(color("#6edbd3"))
        term.set_scrollback_lines(5000)
        term.set_scroll_on_keystroke(True)
        term.set_scroll_on_output(False)
        term.set_size(40, 10)
        term.set_hexpand(True)
        term.set_vexpand(True)
        term.set_no_show_all(True)
        term.set_input_enabled(False)
        self.pid = None
        self.pending = False
        self.retry = self.failures = self.started = 0
        self.terminating = None
        term.connect("child-exited", self.exited)

    def exited(self, widget, code):
        self.pid = None
        self.terminating = None
        self.pending = False
        widget.set_input_enabled(False)
        if time.monotonic() - self.started > 45:
            self.failures = 0
        self.failures = min(self.failures + 1, 6)
        delay = min(60, 2**self.failures)
        self.retry = time.monotonic() + delay
        widget.feed(f"\r\nReattaching to tmux in {delay}s.\r\n".encode())
        print(self.host, "terminal exited", code, "retry in", delay, flush=True)

    def spawned(self, widget, pid, error, *unused):
        self.pending = False
        if error or pid < 1:
            self.exited(widget, -1)
            return
        self.pid = pid
        self.grid = None
        widget.set_input_enabled(True)
        print(self.host, "terminal started", pid, flush=True)

    def fit(self):
        # Both clients see the same PTY. Fit its grid on the larger display
        # without sending a resize to the agent that would clip the other view.
        try:
            sizes = subprocess.check_output(
                [
                    *mux_command(self.host),
                    "list-clients",
                    "-F",
                    "#{client_pid} #{client_width} #{client_height}",
                ],
                text=True,
                timeout=2,
                stderr=subprocess.DEVNULL,
            ).splitlines()
            others = [
                (w, h)
                for pid, w, h in (map(int, row.split()) for row in sizes)
                if pid != self.pid
            ]
        except (subprocess.SubprocessError, ValueError):
            return
        term = self.widget
        frame = term.get_toplevel()
        width = frame.get_allocated_width() - 3
        height = frame.get_allocated_height() - 3
        grid = (width, height, tuple(others))
        if self.grid == grid or width < 320 or height < 150:
            return
        self.grid = grid
        self.inset(0, 0)
        term.set_cell_height_scale(1)
        term.set_cell_width_scale(1)
        term.set_font_scale(1)
        if not others:
            return
        columns, rows = map(min, zip(*others))
        cw = width // max(1, columns)
        ch = height // max(1, rows)
        factor = min(cw / term.get_char_width(), ch / term.get_char_height(), 4)
        if factor <= 1:
            return
        term.set_font_scale(factor)
        while (
            term.get_char_width() > cw or term.get_char_height() > ch
        ) and factor > 1:
            factor = max(1, factor - 0.05)
            term.set_font_scale(factor)
        term.set_cell_width_scale(min(2, max(1, cw / term.get_char_width())))
        term.set_cell_height_scale(min(2, max(1, ch / term.get_char_height())))
        self.inset(
            max(0, width - columns * term.get_char_width()),
            max(0, height - rows * term.get_char_height()),
        )
        print(
            self.host,
            "seat grid",
            columns,
            rows,
            "cell",
            term.get_char_width(),
            term.get_char_height(),
            flush=True,
        )

    def inset(self, horizontal, vertical):
        self.widget.set_margin_start(horizontal // 2)
        self.widget.set_margin_end(horizontal - horizontal // 2)
        self.widget.set_margin_top(vertical // 2)
        self.widget.set_margin_bottom(vertical - vertical // 2)

    def tick(self):
        now = time.monotonic()
        if self.pid:
            if self.seat and now >= self.probe:
                self.probe = now + 5
                self.fit()
            # A stopped tmux viewer can be replaced without losing the SSH session.
            try:
                state = (
                    Path(f"/proc/{self.pid}/stat")
                    .read_text()
                    .rsplit(")", 1)[1]
                    .split()[0]
                )
                if state in ("T", "t"):
                    if self.terminating is None:
                        self.terminating = now
                        os.kill(self.pid, signal.SIGTERM)
                        os.kill(self.pid, signal.SIGCONT)
                if self.terminating is not None and now - self.terminating > 4:
                    os.kill(self.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            except FileNotFoundError:
                pass
            return
        if self.pending or not self.widget.get_visible() or now < self.retry:
            return
        self.started = now
        self.pending = True
        self.widget.reset(True, False)
        command = attachment(self.host, seat=self.seat)
        # The separate unit outlives resizes, detach and GUI exit.
        unit = f"strix-terminal@{self.host}.service"
        subprocess.run(["systemctl", "--user", "--no-block", "start", unit], timeout=5)
        if not endpoint(self.host).is_socket():
            self.pending = False
            self.retry = now + 2
            return
        self.widget.spawn_async(
            Vte.PtyFlags.DEFAULT,
            "/",
            command,
            ["TERM=xterm-256color"],
            GLib.SpawnFlags.DEFAULT,
            None,
            None,
            10000,
            None,
            self.spawned,
            None,
        )
