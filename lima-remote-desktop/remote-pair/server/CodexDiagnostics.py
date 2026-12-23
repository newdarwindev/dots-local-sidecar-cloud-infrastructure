"""Show completed Codex console events from the Windows user's RemotePair projects."""

import json
import re
import sys
import time
from collections import deque
from datetime import datetime
from pathlib import Path

SESSIONS = Path.home() / ".codex" / "sessions"
PROJECTS = Path.home() / "Projects" / "RemotePair"
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]")
SECRET = re.compile(
    r"(?i)(\b(?:authorization|proxy-authorization|password|passwd|api[_-]?key|"
    r"access[_-]?token|refresh[_-]?token|client[_-]?secret|cookie|set-cookie)"
    r"""[ \t"']*[:=][ \t]*).+"""
)
TOKEN = re.compile(r"\b(?:sk-[\w-]{16,}|gh[pousr]_\w{16,}|github_pat_\w{16,})")


def clean(value):
    text = CONTROL.sub("", str(value).replace("\r\n", "\n"))
    return TOKEN.sub("[redacted]", SECRET.sub(r"\1[redacted]", text))


def render(record):
    """Allow only public terminal events. Leave prompts and internal records out."""
    data = record["payload"]
    if record["type"] == "turn_context":
        return 96, f"codex  {data.get('model', '')}  {data.get('effort', '')}", ""
    if record["type"] != "event_msg":
        return
    kind = data.get("type")
    if kind == "task_complete":
        return 92, "finished  ·  watching for the next run", ""
    if kind == "turn_aborted":
        return 93, "interrupted", ""
    if kind == "error":
        return 91, "error", str(data.get("message", ""))
    if kind != "item_completed":
        return
    item = data["item"]
    kind = item.get("type")
    if kind == "AgentMessage":
        body = item["content"]
        if isinstance(body, dict):
            body = [body]
        text = "\n".join(p["text"] for p in body if p.get("type") in ("Text", "text"))
        if text:
            return 96, "codex", text
    if kind == "McpToolCall":
        return 95, f"{item['server']} / {item['tool']}  {item['status']}", ""
    if kind == "CommandExecution":
        args = item["command"]
        command = (
            args[-1]
            if any(s.lower() in ("-command", "-c") for s in args)
            else " ".join(args)
        )
        duration = item.get("duration") or {}
        ms = duration.get("secs", 0) * 1000 + duration.get("nanos", 0) // 1_000_000
        code = item.get("exit_code")
        ok = code == 0
        status = (
            "succeeded"
            if ok
            else f"exit {code}" if code is not None else item["status"]
        )
        output = item.get("aggregated_output") or ""
        if len(output) > 16000:
            output = "[earlier output omitted]\n" + output[-16000:]
        return (
            (92 if ok else 91),
            f"exec  ·  {status} in {ms}ms",
            command + "\n" + output,
        )


def events(path, positions, label, pending):
    with path.open("rb") as stream:
        stream.seek(positions[path])
        while True:
            line = stream.readline()
            if not line.endswith(b"\n"):
                return
            positions[path] = stream.tell()
            if b'"event_msg"' not in line[:160] and b'"turn_context"' not in line[:160]:
                continue
            try:
                record = json.loads(line)
                view = render(record)
                if view:
                    pending.append((record["timestamp"], label, view))
            except (ValueError, KeyError, TypeError, AttributeError, IndexError):
                continue


def identify(path):
    with path.open("rb") as stream:
        meta = json.loads(stream.readline())["payload"]
    cwd = Path(meta["cwd"])
    if meta.get("source") not in ("cli", "exec", "vscode") or not cwd.is_relative_to(
        PROJECTS
    ):
        return None
    return f"{cwd.name} / {meta['id'][-6:]}"


def display(stamp, label, view):
    color, action, body = view
    clock = datetime.fromisoformat(stamp).astimezone().strftime("%H:%M:%S")
    print(
        f"\033[90m{clock}  {clean(label)}\033[0m  \033[{color}m{clean(action)}\033[0m"
    )
    if body.strip():
        print(clean(body).rstrip())


def recent_files():
    # The date directory is the start date. Include work from before midnight.
    found = []
    for day in sorted(SESSIONS.glob("????/??/??"), reverse=True):
        found.extend(sorted(day.glob("rollout-*.jsonl"), reverse=True))
        if len(found) >= 32:
            break
    return found[:32]


def follow():
    positions = {}
    labels = {}
    scan = 0
    print(
        "\033[96mCodex diagnostics\033[0m  ·  RemotePair  ·  waiting for console activity"
    )
    while True:
        if time.monotonic() >= scan:
            paths = recent_files()
            for path in paths:
                if path in labels:
                    continue
                try:
                    labels[path] = identify(path)
                except (OSError, ValueError, KeyError, TypeError):
                    continue
                if labels[path]:
                    # Bound the replay for long-running sessions. An incomplete
                    # first record is skipped by the JSON decoder.
                    positions[path] = max(0, path.stat().st_size - 4 * 1024 * 1024)
            for path in set(labels).difference(paths):
                labels.pop(path)
                positions.pop(path, None)
            scan = time.monotonic() + 5
        pending = deque(maxlen=80)
        for path in sorted(positions):
            try:
                size = path.stat().st_size
                if size < positions[path]:
                    positions[path] = 0
                if size > positions[path]:
                    events(path, positions, labels[path], pending)
            except OSError:
                continue
        for stamp, label, view in sorted(pending, key=lambda event: event[0]):
            display(stamp, label, view)
        time.sleep(1)


if __name__ == "__main__":
    sys.stdout.reconfigure(
        encoding="utf-8", errors="replace", newline="\n", line_buffering=True
    )
    try:
        follow()
    except BrokenPipeError:
        pass
