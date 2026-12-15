#!/usr/bin/env python3
"""Enroll local RDP passwords and install the Mac-to-guest keyring unlock agent."""
import ctypes
import getpass
import json
import os
import plistlib
import re
import secrets
import shutil
import subprocess
import sys
from pathlib import Path

INSTANCE = "remote-desktop"
SERVICE = f"Lima.{INSTANCE}.login".encode()
LABEL = f"local.lima.{INSTANCE}.keyring"
GUEST_TOOL = 'exec "$HOME/.local/bin/lima-rdp-secret-service" "$@"'
# The login and daemon must still match when the Mac returns with the unlock
# request. Avoid racing the dashboard's own short-lived D-Bus clients.
SESSION_CHECK = """
set -eu
umask 077
XDG_RUNTIME_DIR="/run/user/$(id -u)"
export XDG_RUNTIME_DIR
export DBUS_SESSION_BUS_ADDRESS="unix:path=$XDG_RUNTIME_DIR/bus"
install -d -m 700 "$XDG_RUNTIME_DIR/rdp-login-dashboard"
exec 8>"$XDG_RUNTIME_DIR/rdp-login-dashboard/keyring.lock"
flock -n 8 || exit 0
desktop=$(loginctl show-seat seat0 -p ActiveSession --value)
[[ $desktop =~ ^[a-zA-Z0-9]+$ ]] || exit 0
[ "$(loginctl show-session "$desktop" -p Name --value)" = "$(id -un)" ] || exit 0
[ "$(loginctl show-session "$desktop" -p Type --value)" = x11 ] || exit 0
[ "$(loginctl show-session "$desktop" -p LockedHint --value)" = no ] || exit 0
daemon=$(systemctl --user show gnome-keyring-daemon.service -p InvocationID --value)
[[ $daemon =~ ^[0-9a-f]{32}$ ]] || exit 0
marker="$XDG_RUNTIME_DIR/rdp-dashboard-unlocked-$desktop"
if [ -e "$marker" ]; then
    previous=$(cat "$marker")
    [ "$previous" != "$daemon" ] || exit 0
    if [ -z "$previous" ]; then
        # Legacy markers have no ID. Require a demonstrably newer service.
        started=$(LC_ALL=C systemctl --user show gnome-keyring-daemon.service -p ActiveEnterTimestamp --value)
        [ -n "$started" ] || exit 0
        [ "$(LC_ALL=C date -d "$started" +%s)" -gt "$(stat -c %Y "$marker")" ] || exit 0
    fi
fi
keyring_state() {
    busctl --user --timeout=2s get-property org.freedesktop.secrets \
        /org/freedesktop/secrets/collection/login org.freedesktop.Secret.Collection Locked
}
mark_unlocked() {
    printf '%s' "$daemon" > "$marker.tmp"
    mv -f "$marker.tmp" "$marker"
}
"""
SESSION_STATE = SESSION_CHECK + """
case "$(keyring_state)" in
    'b false') mark_unlocked ;;
    'b true') printf '%s:%s' "$desktop" "$daemon" ;;
esac
"""
UNLOCK = SESSION_CHECK + """
[ "$desktop:$daemon" = "$1" ] || exit 1
if [ "$(keyring_state)" = 'b true' ]; then
    "$HOME/.local/bin/lima-rdp-secret-service" unlock
fi
[ "$(keyring_state)" = 'b false' ] || exit 1
mark_unlocked
"""


def keychain_password(create=False):
    security = ctypes.CDLL("/System/Library/Frameworks/Security.framework/Security")
    if not create:
        security.SecKeychainSetUserInteractionAllowed(False)

    # This is the macOS local user, which owns the Keychain entry.
    account = os.fsencode(Path.home().name)
    pointer, string, size = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32
    find = security.SecKeychainFindGenericPassword
    find.argtypes = [pointer, size, string, size, string, ctypes.POINTER(size),
                     ctypes.POINTER(pointer), pointer]
    find.restype = ctypes.c_int32
    length, data = size(), pointer()
    status = find(None, len(SERVICE), SERVICE, len(account), account,
                  ctypes.byref(length), ctypes.byref(data), None)
    if status == -25300 and create:  # errSecItemNotFound
        password = secrets.token_urlsafe(32).encode()
        add = security.SecKeychainAddGenericPassword
        add.argtypes = [pointer, size, string, size, string, size, pointer, pointer]
        add.restype = ctypes.c_int32
        if add(None, len(SERVICE), SERVICE, len(account), account, len(password), password, None):
            raise RuntimeError("Cannot create the macOS Keychain entry")
        return password
    if status:
        raise RuntimeError("Cannot read the macOS Keychain entry")
    release = security.SecKeychainItemFreeContent
    release.argtypes = [pointer, pointer]
    try:
        return ctypes.string_at(data, length.value)
    finally:
        release(None, data)


def guest_command(lima):
    return [lima, "shell", "--workdir", "/tmp", INSTANCE]


def enroll(lima):
    payload = {slot: getpass.getpass(f"RDP password for {slot}: ")
               for slot in ("rdp-left", "rdp-right")}
    if not all(payload.values()):
        raise ValueError("RDP passwords must be nonempty")
    payload["master"] = keychain_password(create=True).decode()
    subprocess.run(guest_command(lima) + ["bash", "-c", GUEST_TOOL, "keyring", "enroll"],
                   input=json.dumps(payload).encode(), check=True, timeout=15)


def unlock(lima):
    if not (Path.home() / ".lima" / INSTANCE / "ha.sock").is_socket():
        return
    guest = guest_command(lima)
    result = subprocess.run(guest + ["bash", "-c", SESSION_STATE],
                            capture_output=True, timeout=6, check=False)
    session = result.stdout.decode().strip()
    if result.returncode or not session:
        return
    if not re.fullmatch(r"[a-zA-Z0-9]+:[0-9a-f]{32}", session):
        raise ValueError("Invalid guest session ID")
    subprocess.run(guest + ["bash", "-c", UNLOCK, "unlock", session],
                   input=keychain_password(), check=True, timeout=8)


def install_agent(lima):
    home = Path.home()
    folder = home / "Library/Application Support/Lima Remote Desktop"
    folder.mkdir(mode=0o700, exist_ok=True)
    executable = folder / "unlock-keyring.py"
    shutil.copyfile(Path(__file__).resolve(), executable)
    executable.chmod(0o700)
    agents = home / "Library/LaunchAgents"
    agents.mkdir(mode=0o700, exist_ok=True)
    plist = agents / (LABEL + ".plist")
    with plist.open("wb") as stream:
        plistlib.dump({
            "Label": LABEL,
            "ProgramArguments": ["/usr/bin/python3", str(executable), "unlock", lima],
            "StartInterval": 10,
            "RunAtLoad": True,
            "StandardErrorPath": str(home / "Library/Logs/lima-remote-desktop-keyring.log"),
        }, stream)
    domain = f"gui/{os.getuid()}"
    subprocess.run(["launchctl", "bootout", f"{domain}/{LABEL}"], check=False,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["launchctl", "bootstrap", domain, str(plist)], check=True)


def main():
    os.umask(0o077)
    if sys.argv[1:2] == ["unlock"] and len(sys.argv) == 3:
        unlock(sys.argv[2])
        return
    if len(sys.argv) != 2 or sys.argv[1] not in {"enroll", "install-agent"}:
        sys.exit("Usage: /usr/bin/python3 keyring.py enroll|install-agent")
    if os.environ.get("LIMA_HOME"):
        sys.exit("Use the default Lima home with this recipe")
    lima = shutil.which("limactl")
    if not lima:
        sys.exit("limactl must be on PATH")
    if sys.argv[1] == "enroll":
        enroll(lima)
    else:
        install_agent(lima)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        sys.exit("Lima RDP keyring operation deferred or failed.")
