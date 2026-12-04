#!/usr/bin/env python3
"""Fake local tools behind the SSH transport, using a sample per poll."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import time

command = Path(sys.argv[0]).name
args = sys.argv[1:]
root = Path(os.environ["WORKBENCH_FIXTURES"])

if command in ("desktop-preferences", "rdp-login-dashboard", "wmctrl"):
    sys.exit(0)

if command == "ssh":
    target = args[-1] if "-G" in args else args[args.index("--") + 1] if "--" in args else args[-1]
    host = {"rdp-left": "data.example.test", "rdp-right": "compute.example.test"}[target]
    if "-G" in args:
        print(f"user demo\nhostname {host}")
        sys.exit(0)
    if "--" not in args:
        print(f"demo@{host}:~$\nSSH workbench preview\nSynthetic metrics from test fixtures.", flush=True)
        time.sleep(3)
        title = {"rdp-left": "Indexing fixture data", "rdp-right": "Checking runner state"}[target]
        print(f"\033]2;{title} | demo\a", end="", flush=True)
        while True:
            time.sleep(60)

    count_path = root / f"{target}.count"
    count = int(count_path.read_text()) if count_path.exists() else 0
    count_path.write_text(str(count + 1))
    samples = json.loads((root / "polls.json").read_text())[target]
    sample = samples[min(count, len(samples) - 1)]
    time.sleep(0.9)
    if sample is None:
        sys.exit(255)

    host_root = root / target
    sensor = host_root / "hwmon0"
    sensor.mkdir(parents=True, exist_ok=True)
    (host_root / "stat").write_text("cpu 100 0 0 100 0 0 0 0 0 0\n")
    total_kib = 16 * 1024 * 1024
    available_kib = total_kib * (100 - sample["memory"]) // 100
    (host_root / "meminfo").write_text(f"MemTotal: {total_kib} kB\nMemAvailable: {available_kib} kB\n")
    for name, value in (("input", sample.get("temperature", 50)), ("max", 83), ("crit", 87)):
        (sensor / f"temp1_{name}").write_text(f"{value * 1000}\n")
    os.environ.update(
        PATH=f"{root / 'remote-bin'}:{os.environ['PATH']}",
        METRICS_PROC_ROOT=str(host_root),
        METRICS_NVME_ROOT=str(host_root),
        METRICS_RUNNER_SLOTS=str(root / "slots"),
        WORKBENCH_SAMPLE=json.dumps(sample),
    )
    if target == "rdp-right":
        with sqlite3.connect(Path.home() / ".local/state/runspindle-fleet/fleet.sqlite") as db:
            db.execute("CREATE TABLE IF NOT EXISTS resources (phase, details)")
            db.execute("DELETE FROM resources")
            db.executemany("INSERT INTO resources VALUES (?, ?)", [
                ("registered", '{"job_observation":{"status":"in_progress"}}')
            ] * sample["busy"])
            db.execute("INSERT INTO resources VALUES ('registered', '{\"job_observation\":{\"status\":\"queued\"}}')")
    import shlex
    argv = shlex.split(args[-1])
    os.execvp(argv[0], argv)

sample = json.loads(os.environ["WORKBENCH_SAMPLE"])
if command == "sleep":
    cpu = sample["cpu"]
    (Path(os.environ["METRICS_PROC_ROOT"]) / "stat").write_text(
        f"cpu {100 + cpu} 0 0 {200 - cpu} 0 0 0 0 0 0\n")
elif command == "nvidia-smi":
    print(f"{sample['vram']}, 8192")
elif command == "find":
    print(*(entry.name for entry in Path(args[0]).iterdir() if entry.is_dir()), sep="\n")
elif command == "sqlite3":
    with sqlite3.connect(f"file:{args[1]}?mode=ro", uri=True) as db:
        print(db.execute(args[2]).fetchone()[0])
elif command == "ps":
    print("qemu-system-x86\n" * sample["vms"], end="")
elif command == "df":
    print(f"Avail\n{sample['disk']}G")
elif command == "kubectl":
    if "exec" in args:
        print(sample["merges"])
    else:
        print("langfuse-web-demo 2/2 Running\nlangfuse-clickhouse-0-0-0 1/1 Running")
        print("langfuse-s3-all-in-one-demo", "1/1" if sample["weed_ready"] else "0/1", "Running")
else:
    raise SystemExit(f"Unexpected mock: {command}")
