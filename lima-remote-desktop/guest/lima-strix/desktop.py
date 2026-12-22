"""Lima's per-XRDP Stean view. Reads the existing local VM and telemetry."""
import json
import os
from pathlib import Path
import re
import signal
import socket
import subprocess
import sys
import threading
import time
from xml.etree import ElementTree as ET

SID, DISPLAY = sys.argv[1:]
OWNER = os.environ["LIMA_STEAN_OWNER"]
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}", OWNER):
    raise SystemExit("Invalid dashboard owner")
ROOT = Path(__file__).resolve().parent
RUNTIME = Path(os.environ["XDG_RUNTIME_DIR"])
VIEWER = Path("/srv/stean-deck/state/viewer/display.sock")
ROLES = ("viewer", "left", "right", "kiosk")


def output(*args):
    return subprocess.check_output(args, text=True, timeout=4, stderr=subprocess.DEVNULL)


def session_open():
    try:
        info = output("loginctl", "show-session", SID, "-p", "Service", "-p", "Display", "-p", "State")
        return ("Service=xrdp-sesman" in info and "Display=" + DISPLAY + "\n" in info
                and "State=closing" not in info)
    except (OSError, subprocess.SubprocessError):
        return False


if not session_open() or os.environ.get("DISPLAY") != DISPLAY:
    sys.exit(0)

import cairo
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkX11", "3.0")
gi.require_version("GtkVnc", "2.0")
from gi.repository import Gdk, GdkX11, GLib, Gtk, GtkVnc, Pango


def read_data(name):
    try:
        return json.loads((RUNTIME / ("stean-" + name + ".json")).read_text())
    except (ValueError, OSError):
        return {}


class ActionsPanel:
    """Reflow the local Strix Actions feed. This view never dispatches or retries jobs."""

    @staticmethod
    def alias(name):
        aliases = {
            "runspindle-next-experiment": "next",
            "runspindle-demo-suite": "demo",
            "stean-deck-platform": "stean-deck",
            "meeting-camera-lab": "camera-lab",
            "langfuse-monitor": "langfuse",
            "technical-explainer-video": "explainer",
            "codex-observability-plugin": "codex-obs",
            "dots-local-sidecar-cloud-infrastructure": "dots-infra",
        }
        return aliases.get(name, name.removeprefix("runspindle-"))

    @staticmethod
    def seconds(when, now):
        from datetime import datetime
        if not when:
            return -1
        try:
            return max(0, int(now - datetime.fromisoformat(when.replace("Z", "+00:00")).timestamp()))
        except (TypeError, ValueError, AttributeError):
            return -1

    @staticmethod
    def duration(seconds):
        if seconds < 0:
            return "–"
        for scale, unit in [(86400, "d"), (3600, "h"), (60, "m")]:
            if seconds >= scale:
                return str(seconds // scale) + unit
        return str(seconds) + "s"

    @staticmethod
    def caption(value):
        aliases = {
            "Fixture verification and presentation": "Fixture verify",
            "Fixture presentation": "Fixture present",
            "browser-account-e2e": "browser-acct-e2e",
            "core-temporal-contracts": "temporal contracts",
            "automatic-fleet-reviewed": "auto fleet review",
            "strix-smoke-platform-integration": "smoke integration",
            "strix-queue-qualification": "queue qualification",
            "exact-smoke-evidence-failure": "smoke evidence",
            "platform-pin-selection-audit": "pin selection audit",
            "monitor-readonly-route": "monitor read-only",
            "runner-dispatch-recovery": "dispatch recovery",
            "strix-explicit-workflow-routes": "workflow routes",
            "strix-readonly-recording": "read-only capture",
            "demo-presentation-publisher-handoff": "publisher handoff",
            "candidate-fleet-qualification": "candidate fleet",
            "Staged application bundle validation": "App bundle",
            "Primary infrastructure validation": "Infra validation",
            "console-visual-candidate": "console-visual",
        }
        value = aliases.get(value, value)
        value = re.sub(r"^(codex|feat|fix|ops|prepare|implement|audit|ci|docs)/", "", value)
        value = re.sub(r"-20\d{6}$", "", value)
        return aliases.get(value, value)

    @classmethod
    def build(cls, source, now):
        if source.get("owner") != OWNER:
            return []
        config = source.get("config", {})
        qlimit = int(config.get("queue_timeout_seconds") or 0)
        jlimit = int(config.get("job_timeout_seconds") or 0)
        active, recent, errors, warnings = [], [], [], []
        waiting = late = 0
        for key, record in source.get("runs", {}).items():
            repo = cls.alias(key.split("/")[0])
            for job in record.get("jobs", []):
                state = job.get("status")
                if state not in ("queued", "requested", "waiting", "pending", "in_progress"):
                    continue
                running = state == "in_progress"
                limit = jlimit if running else qlimit
                stamp = job.get("started_at") if running else job.get("created_at")
                age = cls.seconds(stamp, now)
                over = limit > 0 and age >= limit
                waiting += int(not running)
                late += int(over)
                branch = job.get("head_branch") or "–"
                match = re.search(r"(?:^|/)strix-pr-(\d+)-", branch)
                if match:
                    branch = "ci#" + match[1]
                wf = job.get("workflow_name") or "–"
                detail = (job.get("name") or "–").removeprefix(wf + " / ")
                tag = {"in_progress": "Run", "queued": "Queue", "requested": "Req",
                       "waiting": "Wait", "pending": "Pend"}[state]
                active.append((age, ("job", repo, wf, detail, branch, tag, age,
                                     job.get("run_attempt"), job.get("run_id"), int(over))))
        recent = sorted(source.get("recent_job_outcomes", []),
                        key=lambda j: j.get("completed_at") or "", reverse=True)
        outcomes = [j.get("conclusion") for j in recent]
        good, skip, cancel = (outcomes.count(k) for k in ("success", "skipped", "cancelled"))
        failed = sum(v in ("failure", "timed_out", "startup_failure", "action_required") for v in outcomes)
        healthy = all(source.get(k) for k in
                      ("health_inventory_ok", "pr_inventory_ok", "discovery_ok", "slots_ok"))
        route = {True: "OK", False: "Bad"}.get(config.get("runner_routes_ok"), "?")
        rows = [("meta", int(source.get("published") or 0), cls.duration(qlimit),
                 cls.duration(jlimit), route, waiting, late, len(recent), good, failed, skip,
                 cancel, int(healthy), len(source.get("health_runs", {})))]
        rows.extend(row for _, row in sorted(active, key=lambda p: -p[0]))
        for job in recent[:4]:
            wf = job.get("workflow_name") or "–"
            name = (job.get("name") or "–").removeprefix(wf + " / ")
            status = {"success": "Pass", "failure": "Fail", "cancelled": "Stop",
                      "timed_out": "Time", "skipped": "Skip"}.get(job.get("conclusion"), "Other")
            age = cls.seconds(job.get("completed_at"), now)
            rows.append(("done", cls.alias(job.get("repository", "")), wf, name, "–",
                         status, age, job.get("run_attempt"), job.get("run_id"), 0))

        for key, pr in source.get("pr_checks", {}).items():
            name, _, num = key.rpartition("#")
            if not num.isdecimal() or pr.get("state") == "SUCCESS":
                continue
            age = cls.duration(cls.seconds(pr.get("updated"), now))
            state = pr.get("state")
            status = {None: "Missing", "FAILURE": "Failed", "ERROR": "Error",
                      "PENDING": "Pending"}.get(state, "Other") if pr.get("ok") else "Unknown"
            group = errors if status in ("Failed", "Error") else warnings
            group.append((cls.alias(name) + "#" + num, cls.caption(pr.get("branch") or "–"),
                          status, "Draft" if pr.get("draft") else "PR", age, "–", (pr.get("head") or "–")[:7]))
        workflow_warnings = []
        for repo, health in source.get("health_runs", {}).items():
            name = cls.alias(repo)
            if not health.get("ok"):
                warnings.append((name, "Inventory", "Unknown", "API", "–", "–", "–"))
                continue
            seen = set()
            for run in health.get("runs", []):
                seen.add(run.get("workflow_id"))
                outcome = run.get("conclusion")
                if outcome in (None, "success", "skipped", "neutral"):
                    continue
                status = {"failure": "Failed", "cancelled": "Cancel", "timed_out": "Timeout",
                          "action_required": "Action", "startup_failure": "Startup"}.get(outcome, outcome)
                event = run.get("event")
                event = {"workflow_dispatch": "Manual", "workflow_run": "Chain", "pull_request": "PR",
                         "schedule": "Cron", "push": "Push"}.get(event, event)
                group = warnings if outcome == "cancelled" else errors
                group.append((name, cls.caption(run.get("name") or "–"), status, event,
                              cls.duration(cls.seconds(run.get("created_at"), now)),
                              run.get("run_attempt"), run.get("id")))
            for wf in health.get("workflows", []):
                wid = wf.get("id")
                status = "Disabled"
                if wf.get("state") == "active":
                    if wid in seen or health.get("other_runs", {}).get(str(wid)) is not False:
                        continue
                    status = "No runs"
                workflow_warnings.append((name, cls.caption(wf.get("name") or "–"), status,
                                          "Flow", "–", "–", wid))
        rows.extend(("error", *item) for item in errors)
        rows.extend(("warn", *item) for item in warnings + workflow_warnings)
        return rows

    @classmethod
    def publish(cls, source, now):
        def safe(value):
            return re.sub(r"[\x00-\x1f\x7f]", " ", str(value))[:192] if value not in ("", None) else "–"
        rows = cls.build(source, now)
        if rows:
            temp = ROOT / "actions.new"
            temp.write_text("".join("\t".join(map(safe, row)) + "\n" for row in rows))
            temp.replace(ROOT / "actions.tsv")


class MergePanel:
    """Join the local Strix inventory with head-matched read-only GitHub metadata."""
    fragment = """
      fragment Pull on PullRequest {
        number state headRefOid updatedAt mergeStateStatus mergeable reviewDecision
        changedFiles isDraft reviewThreads(first:50){totalCount nodes{isResolved}}
        commits(last:1){nodes{commit{statusCheckRollup{
          state contexts(first:75){totalCount nodes{
            ... on CheckRun { name conclusion status }
            ... on StatusContext { context state }
          }}
        }}}}
      }
    """

    def __init__(self):
        self.worker = None
        self.last = {}
        self.retry = self.checked = 0
        self.refresh()
        GLib.timeout_add_seconds(15,self.refresh)

    def refresh(self):
        if not self.worker or not self.worker.is_alive():
            self.worker = threading.Thread(target=self.render,daemon=True)
            self.worker.start()
        return True

    def query(self, tracked, now):
        parts = ["rateLimit { remaining }"]
        for i,(repo,number) in enumerate(tracked):
            parts.append(f'p{i}:repository(owner:"{OWNER}",name:"{repo}")'
                         f'{{pullRequest(number:{number}){{...Pull}}}}')
        query = "query { "+" ".join(parts)+" } "+self.fragment
        self.retry=now+600
        reply=subprocess.run(["/usr/bin/gh","api","--hostname","github.com","graphql",
                    "-f","query="+query],env=dict(os.environ,GH_PROMPT_DISABLED="1"),
                    cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=16)
        if reply.returncode:
            return
        data=json.loads(reply.stdout)["data"]
        fresh={}
        for i,key in enumerate(tracked):
            pr=(data.get(f"p{i}") or {}).get("pullRequest")
            if pr and pr["state"]=="OPEN" and pr["number"]==key[1]:
                fresh[key]=pr
        self.retry=now+(3600 if data["rateLimit"]["remaining"]<200 else 180)
        self.checked=now
        self.last=fresh

    @staticmethod
    def age(date):
        from datetime import datetime
        if not date:
            return "–"
        seconds=max(0,time.time()-datetime.fromisoformat(date.replace("Z","+00:00")).timestamp())
        for scale,suffix in [(86400,"d"),(3600,"h"),(60,"m")]:
            if seconds>=scale:
                return f"{int(seconds//scale)}{suffix}"
        return "<1m"

    @staticmethod
    def checks(item,cached):
        states={None:"None","FAILURE":"Fail","ERROR":"Error","PENDING":"Wait","SUCCESS":"Pass*"}
        if not item:
            return states.get(cached.get("state"),"?") if cached.get("ok") else "?"
        tip=(item.get("commits") or {}).get("nodes") or []
        if not tip:
            return "?"
        roll=tip[0]["commit"].get("statusCheckRollup")
        if not roll or not roll["contexts"]["totalCount"]:
            return "None"
        contexts=roll["contexts"]
        records=contexts["nodes"]
        if len(records)<contexts["totalCount"]:
            return states.get(roll["state"],"?")
        passed=failed=pending=other=0
        for record in records:
            state=record.get("conclusion") or record.get("state") or record.get("status")
            if state=="SUCCESS":
                passed+=1
            elif state in ("FAILURE","ERROR","CANCELLED","TIMED_OUT","ACTION_REQUIRED",
                           "STARTUP_FAILURE","STALE"):
                failed+=1
            elif state in ("SKIPPED","NEUTRAL"):
                other+=1
            else:
                pending+=1
        if records and all(r.get("name")=="measure" for r in records) and passed==len(records):
            return "KPI only"
        return f"{passed}/{failed}/{pending}"+("*" if other else "")

    def details(self,name,num,cached,live):
        item=self.last.get((name,num)) if live else None
        head=cached.get("head") or ""
        if not item or not head or item.get("headRefOid")!=head:
            item=None
        gate=review=threads=files="?"
        ci=self.checks(item,cached)
        if item:
            gate={"CLEAN":"Clean","DIRTY":"Conflict","BEHIND":"Behind","BLOCKED":"Blocked",
                  "UNSTABLE":"Unstable","HAS_HOOKS":"Hooks","DRAFT":"Draft"}.get(
                  item["mergeStateStatus"],"?")
            if item["mergeable"]=="CONFLICTING":
                gate="Conflict"
            review={None:"–","APPROVED":"OK","CHANGES_REQUESTED":"Edit",
                    "REVIEW_REQUIRED":"Req"}.get(item["reviewDecision"],"?")
            notes=item["reviewThreads"]
            threads=str(sum(not n["isResolved"] for n in notes["nodes"]))
            if len(notes["nodes"])<notes["totalCount"]:
                threads+="+"
            files=str(item["changedFiles"])
        if (item or {}).get("isDraft",cached.get("draft")):
            gate="Draft"
        alias={"runspindle":"runspindle","langfuse-monitor":"langfuse"}.get(name,
                    name.removeprefix("runspindle-"))
        age=self.age((item or {}).get("updatedAt") or cached.get("updated"))
        return ("pr",alias,num,gate,ci,review,threads,files,head[:7] or "?",age)

    def collect(self,source,now):
        if source.get("owner") != OWNER:
            return []
        repos={r["name"]:r for r in source["repos"] if re.fullmatch(r"[A-Za-z0-9_.-]+",r["name"])}
        tracked={}
        for ref,item in source.get("pr_checks",{}).items():
            name,_,num=ref.rpartition("#")
            if (name in repos and num.isdecimal() and 0<int(num)<100000000
                    and repos[name]["pullRequests"]["totalCount"]>0):
                tracked[name,int(num)] = item
        listed=sorted(tracked,key=lambda k:(list(repos).index(k[0]),k[1]))
        if (listed and now>=self.retry and source.get("pr_inventory_ok")
                and now>=(source.get("backoff_until") or 0)):
            try:
                self.query(listed[:60],now)
            except (OSError,subprocess.SubprocessError,ValueError,KeyError,TypeError):
                self.retry=now+600
        live=now-self.checked<420
        age=now-float(source.get("pr_inventory_checked") or 0)
        rows=[("summary",len(repos),sum(r["pullRequests"]["totalCount"] for r in repos.values()),
               sum(bool(row.get("draft")) for row in tracked.values()),int(now-self.checked) if live else -1,
               int(age) if source.get("pr_inventory_ok") else -1)]
        rows.extend(self.details(n,i,tracked[n,i],live) for n,i in listed)
        jobs={}
        for key,run in source.get("runs",{}).items():
            repo=key.split("/")[0]
            for job in run.get("jobs",[]):
                if job.get("status") in ("queued","in_progress","waiting","pending","requested"):
                    jobs[repo]=jobs.get(repo,0)+1
        for name,entry in repos.items():
            if any(k[0]==name for k in tracked):
                continue
            ref=entry.get("defaultBranchRef") or {}
            tip=ref.get("target") or {}
            feed=source.get("recent_runs",{}).get(name,{})
            events=[r for r in feed.get("runs",[]) if r.get("head_branch")==ref.get("name")]
            last=max(events,key=lambda r:r.get("created_at",""),default={})
            state=last.get("conclusion") or last.get("status")
            badge={"success":"Pass","failure":"Fail","cancelled":"Cancel","timed_out":"Timeout",
                   "in_progress":"Run","queued":"Queue","skipped":"Skip","neutral":"Neutral",
                   None:"–"}.get(state,"Other")
            rows.append(("repo",name,self.age(entry.get("pushedAt")),tip.get("oid","")[:7] or "–",
                         badge,jobs.get(name,0),entry["issues"]["totalCount"],entry["pullRequests"]["totalCount"],
                         self.age(last.get("created_at"))))
        return rows

    def render(self):
        try:
            source=json.loads((RUNTIME/"conky-actions.json").read_bytes())
            now = time.time()
            try:
                ActionsPanel.publish(source, now)
            except (OSError, TypeError, ValueError, KeyError, IndexError, AttributeError) as exc:
                print("Actions summary unavailable", type(exc).__name__, flush=True)
            rows=self.collect(source,now)
            if rows:
                tmp=ROOT/"merges.new"
                tmp.write_text("".join("\t".join(map(str,row))+"\n" for row in rows))
                tmp.replace(ROOT/"merges.tsv")
        except (OSError,TypeError,ValueError,KeyError,IndexError) as exc:
            print("PR summary unavailable",type(exc).__name__,flush=True)


class Workloads:
    """Read only VM resource counters, container names and pod status/usage."""
    def __init__(self):
        self.samples = {}
        self.worker = None
        self.refresh()
        GLib.timeout_add_seconds(12, self.refresh)

    def refresh(self):
        if not self.worker or not self.worker.is_alive():
            self.worker = threading.Thread(target=self.collect, daemon=True)
            self.worker.start()
        return True

    @staticmethod
    def read(*argv):
        try:
            text = subprocess.check_output(argv, text=True, timeout=4,
                       env=dict(os.environ, K3S_CONFIG_FILE="/dev/null"),
                       stderr=subprocess.DEVNULL)
            return [line.split() for line in text.splitlines() if line.strip()]
        except (OSError, subprocess.SubprocessError):
            return None

    def machines(self):
        rows = self.read("systemctl", "--user", "show", *(f"sdp-{r}.service" for r in ROLES),
                         "-p", "Id", "-p", "MainPID") or []
        names = {}
        role = ""
        for fields in rows:
            key,_,value = fields[0].partition("=")
            if key=="Id":
                role = value.removesuffix(".service")
            if key=="MainPID" and value!="0":
                names[value] = role or "VM "+value
        tick = os.sysconf("SC_CLK_TCK") * (os.cpu_count() or 1)
        now = time.monotonic()
        fresh = {}
        result = []
        for proc in self.read("ps", "-e", "-o", "pid=,comm=") or []:
            if len(proc)<2 or not proc[1].startswith(("qemu-system", "qemu-kvm", "firecracker")):
                continue
            pid = proc[0]
            try:
                fields = Path("/proc",pid,"stat").read_text().rsplit(")",1)[1].split()
                key = pid, fields[19]  # Linux PID and start tick
                cpu = int(fields[11])+int(fields[12])
                mem = int(fields[21])*os.sysconf("SC_PAGE_SIZE")/2**20
                share = "–"
                if key in self.samples:
                    last, before = self.samples[key]
                    share = f"{max(0,cpu-before)*100/(tick*(now-last)):.1f}%"
                rss = f"{mem/1024:.2f}G" if mem>=1024 else f"{mem:.0f}M"
                result.append(("vm", names.get(pid,"VM "+pid),share,rss))
                fresh[key]=now,cpu
            except (OSError, ValueError, IndexError):
                continue
        self.samples=fresh
        return sorted(result,key=lambda v:v[1])

    def collect(self):
        try:
            rows = [("stamp",int(time.time())),*self.machines()]
            kubectl = "/usr/local/bin/kubectl"
            pods = self.read(kubectl,"get","pods","-A","--no-headers","--request-timeout=3s",
                        "-o","custom-columns=NS:.metadata.namespace,POD:.metadata.name,"
                        "STATE:.status.phase,READY:.status.containerStatuses[*].ready")
            metrics = self.read(kubectl,"top","pods","-A","--no-headers","--request-timeout=3s")
            usage = {(r[0],r[1]):r[2:4] for r in metrics or [] if len(r)==4}
            titles = {"coredns":"CoreDNS", "local-path-provisioner":"Local provisioner",
                      "metrics-server":"Metrics server","nvidia-device-plugin-daemonset":"NVIDIA plugin",
                      "cuda-payload":"CUDA payload"}
            if pods is None:
                rows.append(("item","Kubernetes","unavailable","–","–","warn"))
            else:
                for pod in sorted(pods,key=lambda p:p[2]=="Succeeded"):
                    if len(pod)!=4:
                        continue
                    ns,name,phase,ready=pod
                    caption=re.sub(r"-(?:[0-9a-z]{8,10}-)?[a-z0-9]{5}$","",name)
                    caption=next((v for k,v in titles.items() if name.startswith(k+"-")),caption)
                    flags=ready.split(",")
                    ok=flags.count("true")
                    state=f"{ok}/{len(flags)}" if phase=="Running" else phase
                    tone="ok" if ok==len(flags) and phase=="Running" else "warn"
                    if phase=="Succeeded":
                        state,tone="Done","done"
                    cpu,ram=usage.get((ns,name),("–","–"))
                    rows.append(("item",caption,state,cpu,ram,tone))
            for engine in ("docker","podman"):
                values=self.read("/usr/bin/"+engine,"ps","--format","{{.Names}}")
                rows.append((engine,len(values) if values is not None else "–"))
                for parts in values or []:
                    rows.append(("item",parts[0],engine.title(),"–","–","ok"))
            new=ROOT/"workloads.new"
            new.write_text("".join("\t".join(map(str,r))+"\n" for r in rows))
            new.replace(ROOT/"workloads.tsv")
        except (OSError,ValueError,IndexError) as exc:
            print("Workload telemetry unavailable",type(exc).__name__,flush=True)


def side_by_side():
    try:
        for line in output("tmux", "list-windows", "-a", "-F",
                           "#{session_name} #{window_id} #{window_zoomed_flag} #{window_layout}").splitlines():
            name, wid, zoom, layout = line.split()
            if name in ("skydive-backlog", "strix-observe") and zoom == "0" and "[" in layout:
                output("tmux", "select-layout", "-t", wid, "even-horizontal")
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    return True


def workspaces():
    rows = output("wmctrl", "-d").splitlines()
    result = {}
    for line in rows:
        number = int(line.split()[0])
        if line.split()[1] == "*":
            result["current"] = number
        if "stean" in line.lower():
            if "📡" in line or "telemetry" in line.lower():
                result["monitor"] = number
            elif "🎮" in line or "workstation" in line.lower():
                result["viewer"] = number
    return result


def fields():
    for row in output("wmctrl", "-lGx").splitlines():
        record = row.split(None, 8)
        if len(record) >= 7:
            yield record


def start_panel():
    # Xfconf on the console and XRDP persists to the same user XML. Give
    # this Xfce panel its own settings bus, profile and runtime lifetime.
    if not session_open():
        return None
    config = ROOT / ("xfce-" + SID)
    # Xfce starts its login panel before this per-session view. Remove that
    # panel on this X display so the compact panel is the sole RDP panel.
    try:
        for line in output("wmctrl", "-lpx").splitlines():
            fields = line.split(maxsplit=5)
            if len(fields) < 4 or fields[3].lower() != "xfce4-panel.xfce4-panel":
                continue
            pid = int(fields[2])
            cmdline = Path(f"/proc/{pid}/cmdline").read_bytes().split(b"\0")[0]
            if Path(os.fsdecode(cmdline)).name != "xfce4-panel":
                continue
            current_config = Path(f"/proc/{pid}/environ").read_bytes()
            if b"XDG_CONFIG_HOME=" + os.fsencode(config) + b"\0" in current_config:
                continue
            os.kill(pid, signal.SIGTERM)
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    channel = config / "xfce4/xfconf/xfce-perchannel-xml/xfce4-panel.xml"
    channel.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    template = Path("/etc/xdg/xfce4/panel/default.xml").read_text()
    # Kali ships a light-profile toggle as a nested XML comment.
    tree = ET.fromstring(re.sub(r"<!-- Light panel.*?<!---->", "", template, flags=re.S))
    panels = tree.find("property[@name='panels']")
    panel = panels.find("property[@name='panel-1']")
    def prop(parent, name, kind, value):
        entry = parent.find(f"property[@name='{name}']")
        if entry is None:
            entry = ET.SubElement(parent, "property", name=name)
        entry.set("type", kind)
        entry.set("value", str(value))
    prop(panels,"dark-mode","bool","true")
    prop(panel,"size","uint",16)
    prop(panel,"icon-size","uint",12)
    prop(panel,"autohide-behavior","uint",0)
    prop(panel,"disable-struts","bool","false")
    prop(panel,"enter-opacity","uint",100)
    prop(panel,"leave-opacity","uint",100)
    prop(panel,"background-style","uint",1)
    color = ET.SubElement(panel,"property",name="background-rgba",type="array")
    for v in (.063,.105,.165,.08):
        ET.SubElement(color,"value",type="double",value=str(v))
    # Keep the packaged menu, pager, task buttons and session indicators on
    # the sole RDP panel. Skip the packaged external command monitor.
    keep = {"1","2","3","4","6","7","8","9","10","11","12","13",
            "14","16","17","18","19","21","22"}
    ids = panel.find("property[@name='plugin-ids']")
    ids[:] = [v for v in ids if v.get("value") in keep]
    plugins = tree.find("property[@name='plugins']")
    plugins[:] = [p for p in plugins if p.get("name","").split("-")[-1] in keep]
    clock = plugins.find("property[@name='plugin-19']")
    prop(clock, "digital-time-font","string","Lato Semibold Italic 8")
    prop(clock, "digital-time-format","string","%a  %d %b   %H:%M")
    ET.ElementTree(tree).write(channel, encoding="UTF-8", xml_declaration=True)
    css = config / "gtk-3.0/gtk.css"
    css.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    css.write_text("wnck-pager { font-family: Lato; font-size: 8px; "
                   "font-style: italic; font-weight: 600; }\n")
    env = dict(os.environ, XDG_CONFIG_HOME=str(config), XFCE_PANEL_MIGRATE_DEFAULT="1")
    for key in ("DBUS_SESSION_BUS_ADDRESS", "SESSION_MANAGER"):
        env.pop(key, None)
    return subprocess.Popen(["dbus-run-session","--","xfce4-panel","--sm-client-disable"],
                            env=env, stdin=subprocess.DEVNULL)


def session_panel():
    try:
        return start_panel()
    except (OSError, ET.ParseError, AttributeError, ValueError) as exc:
        print("Panel profile unavailable:", type(exc).__name__, flush=True)
        return None


def bounds(windows):
    root = Gdk.get_default_root_window()
    width, height = root.get_width(), root.get_height()
    top = min((int(r[5]) for r in windows if r[6].lower()=="xfce4-panel.xfce4-panel"
               and int(r[4]) >= width*.75 and int(r[3])==0 and 12 <= int(r[5]) <= 80),default=23)
    height -= top
    if width < 720 or height < 200:
        return None
    # The image gets all available height. Controls live alongside the picture.
    # Reserve the two Conky minima only on unusually narrow displays.
    gap = 4
    minimum = min(540, round(width*.46))
    deck = min(round(height * 16/9) + RAIL, width-minimum-gap*2)
    side = width-deck-gap*2
    actions = min(round(side*.60), max(333, round(side*.525)))
    return ((0, top, deck, height),
            (deck+gap, top, side-actions, height),
            (width-actions, top, actions, height))


def configure_conky(rect, kind):
    title, klass, interval = {
        "repositories": ("Conky Runspindle Repositories", "ConkyRepos", 3),
        "actions": ("Conky Actions, Workloads and Storage", "ConkyActions", 1),
    }[kind]
    info = output("xdpyinfo")
    dpi = int(re.search(r"resolution:\s+(\d+)x", info)[1])
    x, y, w, h = (round(v * 96 / dpi) for v in rect)
    path = ROOT / (kind + ".conf")
    path.write_text(f"""conky.config = {{
    alignment='top_left', gap_x={x}, gap_y={y}, minimum_width={w}, maximum_width={w},
    minimum_height={h}, border_inner_margin=0, border_outer_margin=0, border_width=0,
    own_window=true, own_window_type='desktop', own_window_title='{title}',
    own_window_class='{klass}', own_window_colour='#0e1725',
    own_window_hints='undecorated,sticky,below,skip_taskbar,skip_pager',
    double_buffer=true, update_interval={interval}, use_xft=true, override_utf8_locale=true,
    draw_borders=false, draw_shades=false, draw_outline=false,
    lua_load='{ROOT}/repos.lua', lua_draw_hook_post='{kind}',
}}
conky.text = [[${{voffset 2}}]]
""")
    return subprocess.Popen(["conky", "-c", str(path)])


RAIL = 50
CSS = b"""
window {background:#0e1725;color:#eaf3ff;}
label {font: 13px Lato; color:#d5e0ed;}
.head {background:#14243a; border-top:3px solid #5ee1bb; padding:4px 9px;}
.title {font:bold 16px Lato; color:#eef6ff;}
.section {font:bold 11px Lato; color:#93b9e1;}
.value {font:bold 14px Lato; color:#eff5ff;}
.row {background:#152336; border-radius:6px; padding:6px 9px;}
.good {color:#61e2bd;}
.pending {color:#ffce7b;}
.muted {color:#a8bbd1;}
button {font:bold 12px Lato; background:#243a54; border:none; border-radius:5px;
        color:#cae8ff; min-height:20px; padding:2px 9px; box-shadow:none;}
button:hover {background:#365576;}
.rail {background:#142338; border-left:1px solid #304560;}
.rail label {font:bold 12px Lato;}
.rail button {padding:4px 1px; margin:1px 2px; min-height:22px;}
.rail .selected {background:#226354;}
.rail .selected label {color:#e0fff6;}
.rail .brand {color:#81e6cb; font:bold 14px Lato;}
.rail .status {color:#67e2c0; font:bold 12px Lato;}
.slim button {padding:3px 0; margin:1px 0; min-width:9px; min-height:31px;}
.slim label {font:bold 11px Lato;}
scrolledwindow, viewport {border:none; padding:0; background:#080d15;}
"""


def label(text, style="", align=0):
    item = Gtk.Label(label=text, xalign=align)
    item.set_ellipsize(Pango.EllipsizeMode.END)
    for part in style.split():
        item.get_style_context().add_class(part)
    return item


def button(text, callback):
    item = Gtk.Button(label=text)
    item.connect("clicked", callback)
    item.set_focus_on_click(False)
    return item


def frame_window(title, wm_class, workspace):
    win = Gtk.Window(title=title)
    win.set_wmclass(wm_class, wm_class)
    win.set_decorated(False)
    win.set_focus_on_map(False)
    win.set_skip_taskbar_hint(True)
    win.set_skip_pager_hint(True)
    win.connect("delete-event", lambda *_: True)
    win.realize()
    frame = win.get_window()
    frame.set_user_time(0)
    frame.get_display().sync()
    output("xprop", "-id", hex(frame.get_xid()), "-f", "_NET_WM_DESKTOP", "32c",
           "-set", "_NET_WM_DESKTOP", str(workspace))
    win.connect_after("map", lambda *_: frame.move_to_desktop(workspace))
    return win


def pane(title, wm_class, workspace, dest, action):
    win = frame_window(title, wm_class, workspace)
    box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
    win.add(box)
    head = Gtk.Box(spacing=9)
    head.get_style_context().add_class("head")
    box.pack_start(head, False, False, 0)
    head.pack_start(label(title, "title"), True, True, 0)
    nav = Gtk.Box(spacing=8)
    nav.set_border_width(6)
    box.pack_end(nav, False, False, 0)
    nav.pack_end(button(action, lambda _: output("wmctrl", "-s", str(dest))), False, False, 0)
    return win, box, head, nav


def place(win, rect):
    x, y, w, h = rect
    win.move(x, y)
    win.resize(w, h)
    if not win.get_visible():
        win.show_all()


class Deck:
    def __init__(self, desks):
        self.window = frame_window("Stean Deck · Workstation", "SteanWorkstation", desks["viewer"])
        outer = Gtk.Box()
        self.window.add(outer)
        self.box = Gtk.Box()
        outer.pack_start(self.box, False, False, 0)
        self.align = Gtk.Alignment.new(.5, .5, 0, 0)
        self.box.pack_start(self.align, True, True, 0)
        self.scroll = Gtk.ScrolledWindow()
        self.scroll.set_policy(Gtk.PolicyType.EXTERNAL, Gtk.PolicyType.EXTERNAL)
        self.scroll.set_shadow_type(Gtk.ShadowType.NONE)
        self.align.add(self.scroll)
        self.body = Gtk.Viewport()
        self.body.set_shadow_type(Gtk.ShadowType.NONE)
        self.scroll.add(self.body)
        nav = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.nav = nav
        nav.set_size_request(RAIL, 1)
        nav.get_style_context().add_class("rail")
        self.box.pack_end(nav, False, False, 0)
        brand = label("Stean", "brand", .5)
        self.brand = brand
        brand.set_margin_top(11)
        nav.pack_start(brand, False, False, 0)
        self.state = label("Waiting", "status", .5)
        self.state.set_margin_bottom(8)
        nav.pack_start(self.state, False, False, 0)
        self.expanded = False
        self.size = None
        self.mode = "All"
        self.native = False
        self.controls = {}
        self.vnc = None
        self.timer = None
        for key in ("All", "Left", "Right", "SSH", "1:1"):
            control = button(key, lambda _, key=key: self.select(key))
            self.controls[key] = control
            nav.pack_start(control, False, False, 0)
        self.controls["1:1"].set_tooltip_text("Actual pixels · scroll to inspect any pane")
        status = button("Stats", lambda _: output("wmctrl", "-s", str(desks["monitor"])))
        self.stats = status
        status.set_tooltip_text("Open Stean Monitor Controls")
        status.set_margin_bottom(9)
        nav.pack_end(status, False, False, 0)
        self.toggle = button("Full", self.expand)
        nav.pack_end(self.toggle, False, False, 0)
        self.footer = label("", "muted", .5)
        nav.pack_end(self.footer, False, False, 5)
        self.window.add_events(Gdk.EventMask.PROPERTY_CHANGE_MASK)
        self.window.connect("property-notify-event", self.request)
        self.window.connect("configure-event", self.configure)
        self.select("All")
        self.connect()

    def place(self, rect):
        self.size = rect
        self.render()
        if not self.expanded:
            place(self.window, rect)
        self.mask()

    def configure(self, *_):
        GLib.idle_add(self.mask)
        return False

    def mask(self):
        if not self.size:
            return False
        # Cut out the whole Conky area at the X11 level. No guest pixels,
        # dimming layer, input interception or black bars in either column.
        frame = self.window.get_window()
        _, x, _ = frame.get_origin()
        edge = self.size[2] + 4
        visible = max(1, min(frame.get_width(), edge - x))
        area = cairo.Region(cairo.RectangleInt(0,0,visible,frame.get_height()))
        frame.shape_combine_region(area,0,0)
        frame.input_shape_combine_region(area,0,0)
        frame.get_display().flush()
        return False

    def request(self, window, event):
        # A local X11 control for switching the same views from the keyboard.
        if event.atom.name() == "_STEAN_VIEW":
            prop = output("xprop", "-id", hex(window.get_window().get_xid()), "_STEAN_VIEW")
            key = prop.partition(" = ")[-1].strip().strip('"')
            if key in self.controls:
                self.select(key)
            elif key in ("Full","Back") and self.expanded != (key=="Full"):
                self.expand(self.toggle)
        return False

    def select(self, key):
        if key == "1:1":
            self.native = not self.native
        else:
            self.mode, self.native = key, False
        for name, control in self.controls.items():
            style = control.get_style_context()
            chosen = name == self.mode or (name=="1:1" and self.native)
            (style.add_class if chosen else style.remove_class)("selected")
        self.render()

    def render(self):
        if not self.size:
            return False
        w, h = self.size[2:]
        rail = RAIL
        if self.expanded:
            root = Gdk.get_default_root_window()
            w,h = min(w+4,root.get_width()),root.get_height()
            rail = max(13,min(RAIL,w-round(h*16/9)))
        slim = rail < RAIL
        self.box.set_size_request(w,h)
        self.nav.set_size_request(rail,1)
        style = self.nav.get_style_context()
        (style.add_class if slim else style.remove_class)("slim")
        self.brand.set_text("S" if slim else "Stean")
        self.state.set_visible(not slim)
        self.footer.set_visible(not slim and h>360)
        for name, control in self.controls.items():
            control.set_label(name[0] if slim else name)
            if name != "1:1":
                control.set_tooltip_text(name)
        self.stats.set_label("↗" if slim else "Stats")
        self.toggle.set_label("↙" if slim else ("Back" if self.expanded else "Full"))
        self.toggle.set_tooltip_text("Restore" if self.expanded else "Use full height")
        w -= rail
        if not self.vnc or not self.vnc.get_width():
            return False
        if w < 40 or h < 40:
            return False
        vw, vh = self.vnc.get_width(), self.vnc.get_height()
        split = round(vh * 777 / 1080)
        x,y,cw,ch = {"All": (0,0,vw,vh), "Left": (0,0,vw//2,split),
                     "Right": (vw//2,0,vw-vw//2,split),
                     "SSH": (0,split,vw,vh-split)}[self.mode]
        scale = 1 if self.native else min(w/cw,h/ch)
        policy = Gtk.PolicyType.AUTOMATIC if self.native else Gtk.PolicyType.EXTERNAL
        self.scroll.set_policy(policy, policy)
        self.scroll.set_size_request(w if self.native else round(cw*scale),
                                     h if self.native else round(ch*scale))
        self.vnc.set_size_request(round(vw*scale),round(vh*scale))
        if self.timer is not None:
            GLib.source_remove(self.timer)
        def reposition():
            self.timer = None
            self.scroll.get_hadjustment().set_value(round(x*scale))
            self.scroll.get_vadjustment().set_value(round(y*scale))
            return False
        self.timer = GLib.timeout_add(100, reposition)
        return False

    def expand(self, control):
        self.expanded = not self.expanded
        control.set_label("Back" if self.expanded else "Full")
        if self.expanded:
            self.mask()
            self.window.fullscreen()
            self.render()
        else:
            self.render()
            self.window.unfullscreen()
            GLib.timeout_add(240, self.place, self.size)
        GLib.timeout_add(120, self.mask)

    def connect(self):
        if self.vnc:
            return False
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
                client.settimeout(2)
                client.connect(str(VIEWER))
                client.setblocking(True)
                view = GtkVnc.Display()
                view.set_shared_flag(True)
                view.set_scaling(True)
                view.set_keep_aspect_ratio(True)
                view.set_force_size(False)
                view.set_allow_resize(False)
                view.set_pointer_grab(False)
                view.set_keyboard_grab(False)
                view.set_focus_on_click(True)
                view.set_can_focus(True)
                view.connect("vnc-initialized", self.ready)
                view.connect("vnc-disconnected", self.dropped)
                self.vnc = view
                self.body.add(view)
                view.show()
                view.open_fd(client.detach())
        except OSError:
            self.state.set_text("Waiting")
            GLib.timeout_add_seconds(5, self.connect)
        return False

    def ready(self, view):
        self.state.set_text("●  Live")
        self.state.get_style_context().add_class("good")
        self.render()
        print("Workstation connected:", view.get_width(), view.get_height(), flush=True)

    def dropped(self, view):
        if self.vnc is not view:
            return
        self.state.set_text("Retrying")
        self.state.get_style_context().remove_class("good")
        self.body.remove(view)
        self.vnc = None
        GLib.timeout_add_seconds(4, self.connect)


class Monitor:
    def __init__(self, desks, deck):
        self.window, box, head, nav = pane("Stean Monitor Controls", "SteanMonitorControls",
                                      desks["monitor"], desks["viewer"], "‹  Workstation")
        self.deck = deck
        self.stamp = label("", "muted")
        head.pack_start(self.stamp, False, False, 0)
        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        box.pack_start(scroller, True, True, 0)
        body = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        body.set_border_width(13)
        scroller.add(body)
        self.body = body
        self.summary = label("Guest telemetry", "title")
        body.pack_start(self.summary, False, False, 0)
        self.cells = {}
        self.row(("GUEST", "STATE", "CPU", "RAM", "CODEX", "AUDIO"))
        for role in ROLES:
            self.cells[role] = self.row((role.title(), "–", "–", "–", "–", "–"), True)
        body.pack_start(label("ACTIVITY", "section"), False, False, 3)
        self.activity = label("")
        self.traces = label("")
        self.audio = label("")
        self.preview = label("")
        for item in (self.activity, self.traces, self.audio, self.preview):
            body.pack_start(item, False, False, 0)
        self.previous = {}
        self.sample()
        GLib.timeout_add_seconds(5, self.sample)

    def row(self, values, data=False):
        band = Gtk.Box(spacing=3)
        band.set_homogeneous(True)
        if data:
            band.get_style_context().add_class("row")
        else:
            band.set_margin_start(9)
            band.set_margin_end(9)
        self.body.pack_start(band, False, False, 0)
        cells = []
        for i, value in enumerate(values):
            style = ("value" if i==0 else "") if data else "section"
            item = label(value, style, 0 if i==0 else 0.5)
            band.pack_start(item, True, True, 0)
            cells.append(item)
        return cells

    def sample(self):
        try:
            state = output("systemctl", "--user", "show",
                           *(f"sdp-{role}.service" for role in ROLES),
                           "-p", "Id", "-p", "ActiveState", "-p", "MemoryCurrent",
                           "-p", "CPUUsageNSec", "-p", "MainPID")
        except (OSError, subprocess.SubprocessError):
            self.stamp.set_text("Sample unavailable")
            return True
        now = time.time()
        self.stamp.set_text(time.strftime("%H:%M:%S"))
        units = {}
        for raw in state.split("\n\n"):
            info = dict(row.split("=",1) for row in raw.splitlines() if "=" in row)
            units[info.get("Id")] = info
        activity = read_data("guest-activity")
        age = max(0, int(now-activity.get("checked",0)))
        guests = activity.get("guest_roles", {}) if age < 90 else {}
        live = 0
        audio_info = []
        for role, cells in self.cells.items():
            meta = units.get(f"sdp-{role}.service", {})
            active = meta.get("ActiveState", "unknown")
            live += active == "active"
            guest = guests.get(role, {})
            counter = meta.get("CPUUsageNSec", "")
            cpu = "–"
            if counter.isdigit():
                seconds = int(counter)/1e9
                pid = meta.get("MainPID")
                if role in self.previous:
                    old_time, old_cpu, old_pid = self.previous[role]
                    if pid == old_pid and now>old_time and seconds>=old_cpu:
                        cpu = f"{100*(seconds-old_cpu)/(now-old_time):.1f}%"
                self.previous[role] = now, seconds, pid
            ram = meta.get("MemoryCurrent", "")
            ram = f"{int(ram)/2**30:.1f} GiB" if ram.isdigit() else "–"
            sound = read_data(role+"-audio")
            audio = sound.get("state","–") if now-sound.get("updated",0)<90 else "–"
            if audio != "–":
                audio_info.append(f"{role.title()}   {sound.get('spoken',0)} spoken")
            for field, value in zip(cells[1:], (active, cpu, ram, guest.get("codex_processes","–"), audio)):
                field.set_text(str(value))
            for i, good in ((1, active=="active"),(5, audio=="ready")):
                ctx = cells[i].get_style_context()
                (ctx.add_class if good else ctx.remove_class)("good")
        self.summary.set_text(f"{live} of 4 guests active")
        health = guests.get("left",{}).get("langfuse_ready")
        status = {True:"ready",False:"offline"}.get(health,"unavailable")
        trace = activity.get("trace_readback","unknown").replace("_"," ") if guests else "unavailable"
        fresh = f"{age}s ago" if guests else "waiting for a fresh reading"
        self.activity.set_text("Guest activity    " + fresh)
        self.traces.set_text(f"Langfuse    {status}        Trace readback    {trace}")
        self.audio.set_text("    ·    ".join(audio_info) or "Audio telemetry unavailable")
        preview = read_data("previews")
        self.preview.set_text("Fixture previews    "+preview.get("state", "unavailable")
                              + "        Writes    "+str(preview.get("writes", "–")))
        self.deck.footer.set_text(f"{live}/4 up")
        self.deck.footer.set_tooltip_text(f"{live}/4 guests active · Langfuse {status}")
        return True


class Desktop:
    def __init__(self):
        self.desks = workspaces()
        self.panels = {}
        self.panel_process = session_panel()
        self.last_panel = time.monotonic()
        self.rects = None
        self.needs_input = set()
        self.deck = Deck(self.desks)
        self.monitor = Monitor(self.desks, self.deck)
        self.workloads = Workloads()
        self.merges = MergePanel()
        self.sync()
        GLib.timeout_add_seconds(3, self.sync)
        side_by_side()
        GLib.timeout_add_seconds(15, side_by_side)
        if self.desks["current"] not in (self.desks["monitor"], self.desks["viewer"]):
            output("wmctrl", "-s", str(self.desks["viewer"]))

    def close_conky(self):
        for child in self.panels.values():
            if child.poll() is not None:
                continue
            child.terminate()
            try:
                child.wait(timeout=2)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()
        self.panels.clear()
        self.needs_input.clear()

    def sync(self):
        try:
            if not session_open():
                Gtk.main_quit()
                return False
            if ((self.panel_process is None or self.panel_process.poll() is not None)
                    and time.monotonic()-self.last_panel>15):
                self.panel_process = session_panel()
                self.last_panel = time.monotonic()
            windows = list(fields())
            rects = bounds(windows)
            if not rects:
                return True
            if self.rects != rects:
                self.close_conky()
                self.deck.place(rects[0])
                place(self.monitor.window, rects[0])
                self.rects = rects
                print("Stean, repositories and Actions:", rects, flush=True)
            elif not self.deck.expanded:
                for row in windows:
                    if row[6] in ("SteanWorkstation.SteanWorkstation",
                                  "SteanMonitorControls.SteanMonitorControls"):
                        if tuple(map(int,row[2:6])) != rects[0]:
                            if row[6].startswith("SteanWorkstation"):
                                self.deck.place(rects[0])
                            else:
                                place(self.monitor.window, rects[0])
            for kind, klass, rect in (("repositories", "ConkyRepos.ConkyRepos", rects[1]),
                                      ("actions", "ConkyActions.ConkyActions", rects[2])):
                child = self.panels.get(kind)
                if child is None or child.poll() is not None:
                    self.panels[kind] = configure_conky(rect, kind)
                    self.needs_input.add(klass)
            # The standard clock relaunches when xrdp renegotiates resolution.
            # Keep this display's compact Actions view above it, even at the
            # same size. Leave the original clock available as a fallback.
            ids = {item[6]: int(item[0], 16) for item in windows
                   if item[6] in ("ConkyClock.ConkyClock", "ConkyActions.ConkyActions")}
            if len(ids) == 2:
                order = [int(i, 16) for i in re.findall(
                    r"0x[0-9a-fA-F]+", output("xprop", "-root", "_NET_CLIENT_LIST_STACKING"))]
                clock = ids["ConkyClock.ConkyClock"]
                actions = ids["ConkyActions.ConkyActions"]
                if clock in order and actions in order and order.index(actions) < order.index(clock):
                    display = Gdk.Display.get_default()
                    above = GdkX11.X11Window.foreign_new_for_display(display, actions)
                    below = GdkX11.X11Window.foreign_new_for_display(display, clock)
                    if above and below:
                        above.restack(below, True)
                        display.flush()
            if self.needs_input:
                for item in fields():
                    if item[6] in self.needs_input:
                        frame = GdkX11.X11Window.foreign_new_for_display(
                            Gdk.Display.get_default(), int(item[0],16))
                        if frame:
                            frame.input_shape_combine_region(cairo.Region(), 0, 0)
                            frame.get_display().flush()
                            self.needs_input.discard(item[6])
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            print(type(exc).__name__, "while waiting for Xfce", flush=True)
        return True


def main():
    css = Gtk.CssProvider()
    css.load_from_data(CSS)
    Gtk.StyleContext.add_provider_for_screen(Gdk.Screen.get_default(), css,
                                             Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)
    for _ in range(30):
        try:
            if {"monitor","viewer","current"} <= workspaces().keys() and bounds(list(fields())):
                break
        except (OSError, subprocess.SubprocessError):
            pass
        time.sleep(1)
    else:
        raise SystemExit("Waiting for the Strix monitor workspaces and clock")
    app = Desktop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        GLib.unix_signal_add(GLib.PRIORITY_DEFAULT, sig, Gtk.main_quit)
    try:
        Gtk.main()
    finally:
        app.close_conky()


if __name__ == "__main__":
    main()
