#!/usr/bin/python3
"""Set GNOME's per-login RDP secret from the encrypted service credential."""

from getpass import getuser
import os
from pathlib import Path
import re

import gi

gi.require_version("Secret", "1")
from gi.repository import GLib, Secret

path = Path(os.environ["CREDENTIALS_DIRECTORY"]) / "remote-rdp"
secret = path.read_text(encoding="ascii").strip()
if not re.fullmatch("[0-9a-f]{48}", secret):
    raise SystemExit("Invalid RDP credential format")
schema = Secret.Schema.new(
    "org.gnome.RemoteDesktop.RdpCredentials",
    Secret.SchemaFlags.NONE,
    {"credentials": Secret.SchemaAttributeType.STRING},
)
value = GLib.Variant(
    "a{sv}",
    {"username": GLib.Variant("s", getuser()), "password": GLib.Variant("s", secret)},
).print_(True)
if not Secret.password_store_sync(
    schema, {}, Secret.COLLECTION_SESSION, "Remote Desktop (SSH tunnel)", value, None
):
    raise SystemExit("RDP session credential unavailable")
