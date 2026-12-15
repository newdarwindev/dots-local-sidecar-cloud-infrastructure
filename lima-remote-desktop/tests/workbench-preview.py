#!/usr/bin/env python3
"""Exercise the real workbench in an isolated tmux server and capture its terminal."""
import argparse
import fcntl
import os
from pathlib import Path
import pty
import re
import selectors
import shutil
import signal
import struct
import subprocess
import tempfile
import termios
import time

from PIL import Image, ImageDraw, ImageFont
import pyte
from wcwidth import wcswidth

HERE = Path(__file__).resolve().parent
COLS, ROWS = 208, 12
PALETTE = {"default": "#d8dee9", "black": "#191b25", "white": "#e5e9f0"}


class RecordingScreen(pyte.Screen):
    # tmux can ask for device information. The recorder only consumes output.
    def report_device_status(self, *args, **kwargs):
        pass

    def report_device_attributes(self, *args, **kwargs):
        pass


def is_emoji(text):
    return any(ord(char) >= 0x1F000 or char in "✅⚠❌❔⚙♨" for char in text)


def draw_glyph(image, draw, position, text, font, emoji, color):
    if is_emoji(text):
        glyph = Image.new("RGBA", (136, 128))
        ImageDraw.Draw(glyph).text((0, 0), text, font=emoji, embedded_color=True)
        box = glyph.getbbox()
        if box:
            glyph = glyph.crop(box)
            glyph.thumbnail((16, 16), Image.Resampling.LANCZOS)
            image.paste(glyph, position, glyph)
            return
    draw.text(position, text, font=font, fill=color)


def render(screen, headers, font, emoji):
    width, height = 8, 19
    image = Image.new("RGB", (COLS * width + 20, 7 * height + 48), "#191b25")
    draw = ImageDraw.Draw(image)
    draw.text((12, 8), "SSH Workbench  /  synthetic fixture playback", font=font, fill="#a9b1c7")
    # The terminal parser and tmux can disagree about the width of an emoji.
    # Draw the border using tmux's expanded styles and each pane's cell range.
    for start, pane_width, header in headers:
        pixel = 10 + start * width
        right = pixel + pane_width * width
        draw.line((pixel, 41, right, 41), fill="#4e5368")
        color = PALETTE["default"]
        for part in re.split(r"(#\[[^\]]+\])", header):
            if part.startswith("#["):
                match = re.search(r"fg=(#[0-9a-f]{6})", part)
                color = match.group(1) if match else PALETTE["default"]
                continue
            for glyph in re.findall(r".[\ufe0e\ufe0f]?", part):
                advance = width * (2 if is_emoji(glyph) else max(1, wcswidth(glyph)))
                if pixel + advance > right:
                    break
                draw.rectangle((pixel, 31, pixel + advance - 1, 48), fill="#191b25")
                draw_glyph(image, draw, (pixel, 31), glyph, font, emoji, color)
                pixel += advance
    for row in range(1, 7):
        for col, cell in screen.buffer[row].items():
            if not cell.data or cell.data == " " or col >= COLS:
                continue
            pos = (10 + col * width, 31 + row * height)
            color = PALETTE.get(cell.fg, cell.fg)
            if len(color) == 6 and all(char in "0123456789abcdef" for char in color):
                color = "#" + color
            draw_glyph(image, draw, pos, cell.data, font, emoji, color)
    return image


def run(root, output, font_path, emoji_path, emoji_size):
    home = root / "home"
    bin_dir = home / ".local/bin"
    remote_bin = root / "remote-bin"
    for directory in (bin_dir, remote_bin, root / "socket", root / "runtime",
                      home / ".local/state/runspindle-fleet"):
        directory.mkdir(parents=True)
    for slot in range(4):
        (root / "slots" / str(slot)).mkdir(parents=True)
    shutil.copyfile(HERE / "fixtures/polls.json", root / "polls.json")
    (bin_dir / "ssh").symlink_to(HERE / "mock-command.py")
    for name in ("sleep", "nvidia-smi", "ps", "df", "kubectl", "find", "sqlite3"):
        (remote_bin / name).symlink_to(HERE / "mock-command.py")
    for name in ("remote-workspace", "remote-pane-metrics", "remote-ssh-session"):
        path = bin_dir / name
        shutil.copyfile(HERE.parent / "guest" / f"{name}.sh", path)
        path.chmod(0o700)

    env = dict(os.environ, HOME=str(home), WORKBENCH_FIXTURES=str(root),
               XDG_RUNTIME_DIR=str(root / "runtime"), XDG_CONFIG_HOME=str(home / ".config"),
               TMUX_TMPDIR=str(root / "socket"), TERM="xterm-256color",
               PATH=f"{bin_dir}:{os.environ['PATH']}")
    for name in ("TMUX", "TMUX_PANE"):
        env.pop(name, None)
    setup = ["bash", str(bin_dir / "remote-workspace"), "--panes-only"]
    subprocess.run(setup, env=env, check=True, timeout=10)

    pid, fd = pty.fork()
    if pid == 0:
        fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", ROWS, COLS, 0, 0))
        os.execvpe("tmux", ["tmux", "-u", "-T", "RGB", "attach", "-t", "remote-ssh"], env)
    screen = RecordingScreen(COLS, ROWS)
    stream = pyte.ByteStream(screen)
    selector = selectors.DefaultSelector()
    selector.register(fd, selectors.EVENT_READ)
    frames = []
    captured = bytearray()
    font = ImageFont.truetype(font_path, 13)
    emoji = ImageFont.truetype(emoji_path, emoji_size)
    events = set()
    start = time.monotonic()
    next_sample = start
    try:
        while time.monotonic() - start < 56:
            if selector.select(0.1):
                data = os.read(fd, 65536)
                captured.extend(data)
                stream.feed(data)
            now = time.monotonic()
            if now < next_sample:
                continue
            next_sample = now + 0.23
            state = subprocess.check_output(
                ["tmux", "list-panes", "-t", "remote-ssh:Hosts", "-F", "#{@remote_metrics}"],
                env=env, text=True,
            )
            left, right = state.splitlines()
            if "▰63%/5.9G" in left and "🌡️54°" in left and "💾182G" in left:
                events.add("services fresh")
            if "♨️85°" in left and "🌿❌" in left and "🧱5" in left:
                events.add("service and temperature warnings")
            if "🟡" in left:
                events.add("stale")
            if "🔴" in left and "♨️85°" in left:
                events.add("offline with last good readings")
            if "🌡️63°" in left and "🌿✅" in left and "🟢" in left:
                events.add("recovered")
            if "🖥3" in right and "🎮0.4/8G" in right and "🏃1/4" in right:
                events.add("compute initial")
            if "🖥6" in right and "🎮6.9/8G" in right and "🏃4/4" in right:
                events.add("compute busy")
            if not left.startswith("⚙️") or not right.startswith("⚙️") or "%" not in left or "%" not in right:
                continue
            rows = subprocess.check_output(
                ["tmux", "list-panes", "-t", "remote-ssh:Hosts", "-F",
                 "#{pane_left} #{pane_width} #{@remote_user_initial}@#{@remote_hostname} #{E:pane-border-format}"],
                env=env, text=True,
            ).splitlines()
            headers = []
            titles = []
            for row in rows:
                offset, pane_width, title, header = row.split(" ", 3)
                titles.append(title)
                headers.append((int(offset), int(pane_width), header))
            for value, memory, tint in ((80, 80, "#fab387"), (100, 95, "#f38ba8")):
                if (f"#[fg={tint}]⚙️{value}%" in headers[1][2] and
                        f"#[fg={tint}]▰{memory}%" in headers[1][2]):
                    events.add(f"CPU and memory at {memory}% threshold")
            if titles == ["d@data.example.test", "d@compute.example.test"]:
                if "✦Indexing data | audit" in headers[0][2] and "✦Checking runner state" in headers[1][2]:
                    events.add("stable hosts and full app titles")
                frames.append(render(screen, headers, font, emoji))
        # Reconfiguring a live workspace must preserve both SSH processes.
        panes = ["tmux", "list-panes", "-t", "remote-ssh:Hosts", "-F"]
        before = subprocess.check_output(panes + ["#{pane_pid}"], env=env)
        subprocess.run(setup, env=env, check=True, timeout=10)
        assert subprocess.check_output(panes + ["#{pane_pid}"], env=env) == before
        for size in (48, 58, 76, 86, 104):
            subprocess.run(["tmux", "resize-pane", "-t", "remote-ssh:Hosts.0", "-x", str(size)],
                           env=env, check=True)
            header = subprocess.check_output(
                panes + ["#{pane_width} #{E:pane-border-format}"], env=env, text=True,
            ).splitlines()[0]
            assert header.startswith(f"{size} "), header
            assert "data.example" in header and "✦Indexing data | audit" in header, header
            assert "#[fg=#949ab2]" in header, header
            assert ("▰" in header) == (size >= 66), header
            assert ("💾" in header) == (size >= 96), header
        events.add("adaptive widths and idempotent setup")
    finally:
        selector.close()
        os.close(fd)
        subprocess.run(["tmux", "kill-server"], env=env, check=False)
        try:
            os.kill(pid, signal.SIGTERM)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
    expected = {"services fresh", "service and temperature warnings", "stale",
                "offline with last good readings", "recovered", "compute initial", "compute busy",
                "stable hosts and full app titles", "CPU and memory at 80% threshold",
                "CPU and memory at 95% threshold"}
    assert expected <= events, f"Missing fixture behavior: {expected - events}"
    terminal = captured.decode(errors="replace")
    for value in ("demo@", ".example.test", "182G", "🔴", "🟡", "🟢", "177G"):
        assert value in terminal, f"Missing from rendered tmux output: {value}"
    assert sum(frame in terminal for frame in "🕛🕒🕕🕘") >= 2, "No poll animation"
    assert "38;2;148;154;178" in terminal, "Elapsed time is missing its muted color"
    assert "38;2;148;226;213" in terminal, "Memory badge is missing its color"
    assert "38;2;203;166;247" in terminal, "GPU badge is missing its color"
    assert len(frames) > 30, "Too few frames with both fixture hosts"
    output.parent.mkdir(parents=True, exist_ok=True)
    frames[0].save(output, save_all=True, append_images=frames[1:], optimize=True,
                   duration=110, loop=0)
    print("Verified live tmux rendering:", ", ".join(sorted(events)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--font", default="/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf")
    parser.add_argument("--emoji-font", default="/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf")
    parser.add_argument("--emoji-size", type=int, default=109)
    options = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ssh-workbench-", dir="/tmp") as temp:
        run(Path(temp), options.output.resolve(), options.font, options.emoji_font, options.emoji_size)
