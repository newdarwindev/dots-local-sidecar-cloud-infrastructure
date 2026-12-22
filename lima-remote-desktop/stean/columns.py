"""Readable vertical columns for the five passive right guest dashboards."""
from pathlib import Path
import os
import re
import socket
import subprocess
import sys
import time

HERE = Path(__file__).resolve()
SOURCE = Path("/opt/stean/modules/monitoring/right/observer.py")
NAMES = {"cluster":"K3s / Pods","docker":"Docker","podman":"Podman",
         "system":"System","user":"User / Jobs"}


def dashboard(role, sample=False):
    sys.path.insert(0, str(SOURCE.parent))
    import observer as obs
    from terminal_view import Screen, GREEN, CYAN, INK, MUTED, RED, AMBER, PURPLE, watch

    get, full = {
        "cluster": (obs.cluster,obs.draw_cluster),
        "docker": (obs.docker,obs.draw_docker),
        "podman": (obs.podman,obs.draw_podman),
        "system": (obs.system_units,obs.services),
        "user": (obs.user_units,obs.draw_user)
    }[role]

    def compact(view, data):
        if view.width>=35:
            full(view,data)
            return
        view.width += 1

        def entry(name, value, tone=GREEN):
            view.line(name, INK, True)
            view.line(str(value), tone)

        def units(items):
            short = {"stean-source-forward":"Source relay","stean-mock-llm":"Mock LLM",
                     "stean-usage.timer":"Usage timer","stean-journal.timer":"Log timer",
                     "stean-monitor-tmux":"tmux monitor","stean-ui":"Desktop"}
            for name,state in items.items():
                title = short.get(name,name.removeprefix("stean-"))
                entry(title,state,GREEN if state=="active" else RED if state=="failed" else AMBER)

        if role=="cluster":
            node=(data.get("node") or "").split()
            ready=node[1] if len(node)>1 else "unavailable"
            view.line("K3s "+ready,GREEN if ready=="Ready" else AMBER,True)
            view.line(str(data["usage"]["availableMiB"])+" MiB free",CYAN)
            view.line(data["stamp"],MUTED)
            view.line()
            if not data["pods"]:
                view.line("No sample", AMBER)
            for name,count,state in sorted(data["pods"],key=obs.is_ready):
                good=obs.is_ready((name,count,state))
                pod = name.replace("runner-observer-fixture","Runner").replace(
                    "local-path-provisioner","Local path").replace(
                    "source-forward","Source relay").replace("metrics-server","Metrics")
                entry(pod, count+" "+state, GREEN if good else AMBER)
        elif role in ("docker","podman"):
            if not data["rows"]:
                view.line("Unavailable" if data["rows"] is None else "No processes",AMBER)
            for name,state,uptime,image in (data["rows"] or [])[:2]:
                entry(name,state,GREEN if state.lower()=="running" else AMBER)
                view.line(uptime,MUTED)
            view.line()
            if role == "docker":
                count=data.get("vms")
                entry("Nested QEMU",count if count is not None else "unavailable",PURPLE)
                view.line()
                units(data["slots"])
            else:
                host=data.get("host") or {}
                entry("Pods",data["pods"] if data["pods"] is not None else "–",CYAN)
                view.line()
                gpu=host.get("gpu")
                if gpu:
                    entry("Strix GPU",f"{gpu['load']}%   {gpu['temperature']}°C",
                          obs.tone(gpu['temperature'],75,90))
                    entry("VRAM (MiB)",f"{gpu['usedMiB']}/{gpu['totalMiB']}",CYAN)
                else:
                    entry("Strix GPU","unavailable",AMBER)
                view.line()
                entry("Runner VMs",host.get("runnerVMs") if host.get("runnerVMs") is not None else "–",PURPLE)
        elif role=="system":
            units(data)
        else:
            items,slots=data
            units(items)
            view.line()
            for raw in slots:
                parts=[part.strip() for part in raw.split("·")]
                value=parts[2] if len(parts)>2 else raw
                if value.startswith("unverified"):
                    value = "unverified"
                label=parts[0] if len(parts)<2 else parts[0].replace("Slot ","#")+" "+parts[1]
                entry(label,value, AMBER if "unverified" in raw or "unavailable" in raw else PURPLE)

    if sample:
        view=Screen(14,18)
        compact(view,get())
        return [re.sub(r"\x1b\[[0-9;]*m","",s).strip() for s in view.rows]
    watch(get,compact,5)


def tmux(*args):
    return subprocess.check_output(["tmux", *args], text=True, timeout=4,
                                   stderr=subprocess.DEVNULL).strip()


def tile(restore=False):
    for attempt in range(25):
        try:
            if int(tmux("display-message","-p","-t","observe:Overview","#{session_attached}")):
                break
        except (ValueError, subprocess.SubprocessError):
            pass
        time.sleep(.4)
    else:
        return
    if not restore:
        for row in tmux("list-windows","-t","=observe","-F",
                        "#{window_id} #{window_zoomed_flag} #{window_layout}").splitlines():
            wid,zoom,layout=row.split()
            if zoom=="0" and "[" in layout:
                tmux("select-layout","-t",wid,"even-horizontal")
    # Only these five installed read-only Python renderers can be refreshed.
    # Match process, argv, pane command and role. Never touch shells or agent jobs.
    fmt="#{pane_id}|#{pane_pid}|#{pane_in_mode}|#{pane_start_command}"
    rows=tmux("list-panes","-t","observe:Overview","-F",fmt).splitlines()
    if len(rows)!=5:
        return
    for row in rows:
        pane,pid,busy,cmd=row.split("|",3)
        cmd=cmd.strip('"')
        role=cmd.split()[-1] if cmd else ""
        if role not in NAMES or busy!="0":
            continue
        orig=["/usr/bin/python3",str(SOURCE),role]
        adapted=["/usr/bin/python3","-IB",str(HERE),role]
        before,after=(adapted,orig) if restore else (orig,adapted)
        try:
            argv=Path("/proc",pid,"cmdline").read_bytes().decode().rstrip("\x00").split("\x00")
        except (OSError,UnicodeError):
            continue
        if argv!=before or cmd!=" ".join(before):
            continue
        if tmux("display-message","-p","-t",pane,"#{pane_pid}") != pid:
            continue
        tmux("respawn-pane","-k","-t",pane,*after)
        if restore:
            tmux("set-option","-pu","-t",pane,"@lima_label")
        else:
            tmux("set-option","-p","-t",pane,"@lima_label",NAMES[role])
    title = "#{pane_title}" if restore else "#{?@lima_label,#{@lima_label},#{pane_title}}"
    tmux("set-option","-w","-t","observe:Overview","pane-border-format",
         " #[fg=#81e6dd,bold]"+title+"#[default] ")


if __name__=="__main__":
    if socket.gethostname().split(".")[0]!="right" or Path.home()!=Path("/home/operator"):
        raise SystemExit("For the Stean right guest only")
    action=sys.argv[1]
    if action=="--check":
        for kind in NAMES:
            print(kind,dashboard(kind,True))
    elif action in ("--tile","--restore"):
        tile(action=="--restore")
    elif action in NAMES:
        dashboard(action)
