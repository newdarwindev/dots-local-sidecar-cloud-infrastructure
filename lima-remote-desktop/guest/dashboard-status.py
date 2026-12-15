#!/usr/bin/env python3
"""Show setup or keyring status without taking focus from the SSH terminal."""
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk

MESSAGES = {
    "locked": (
        "Waiting for the login keyring",
        "Both desktops will connect automatically after unlock.",
    ),
    "missing": (
        "Remote desktops need setup",
        "Configure both RDP targets in targets.env to begin.",
    ),
    "invalid": (
        "Check the RDP settings",
        "Review the accounts, host and certificate pins in targets.env.",
    ),
}


def main(reason):
    heading, detail = MESSAGES[reason]
    window = Gtk.Window(title="Lima dashboard status")
    window.set_decorated(False)
    window.set_accept_focus(False)
    window.set_default_size(520, 1)
    window.set_resizable(False)
    window.set_keep_below(True)
    window.set_skip_taskbar_hint(True)
    window.set_skip_pager_hint(True)
    window.connect("destroy", Gtk.main_quit)
    style = Gtk.CssProvider()
    style.load_from_data(b"""
        window { background: #191b25; border: 1px solid #34394c; }
        label { color: #b3b9ce; font: 11pt Sans; }
        #section { color: #53c6ff; font: bold 10pt Sans; letter-spacing: 2px; }
        #heading { color: #edf0fa; font: bold 17pt Sans; }
    """)
    Gtk.StyleContext.add_provider_for_screen(
        window.get_screen(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, border_width=30)
    for name, text in (("section", "LIMA  /  RDP"), ("heading", heading), ("detail", detail)):
        box.add(Gtk.Label(label=text, name=name))
    window.add(box)

    def place(*_):
        area = Gdk.Display.get_default().get_monitor(0).get_workarea()
        width, height = window.get_size()
        window.move(area.x + (area.width - width) // 2, area.y + area.height * 36 // 100 - height // 2)

    window.get_screen().connect("size-changed", place)
    window.connect("size-allocate", place)
    window.show_all()
    Gtk.main()


if __name__ == "__main__":
    main(sys.argv[1])
