"""Synthetic checks for the opt-in desktop. No X server or GitHub connection required."""
import ast
from pathlib import Path
import re
import subprocess
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

SOURCE = Path(__file__).resolve().parents[1] / "guest" / "lima-strix"


def definitions(filename, names, **bindings):
    """Load only pure definitions, avoiding the live desktop and session bootstrap."""
    path = SOURCE / filename
    code = ast.parse(path.read_text())
    code.body = [node for node in code.body
                 if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in names]
    bindings.update(re=re, time=time, subprocess=subprocess)
    exec(compile(code, str(path), "exec"), bindings)
    return SimpleNamespace(**bindings)


class SteanTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.desktop = definitions("desktop.py", {"ActionsPanel", "MergePanel", "bounds",
                                                  "workspaces", "side_by_side"},
                                   OWNER="sample", ROOT=self.root, RAIL=50)
        self.actions = self.desktop.ActionsPanel
        self.data = {"owner": "sample", "published": 4000, "config": {
            "queue_timeout_seconds": 1800, "job_timeout_seconds": 900, "runner_routes_ok": True}}

    def test_wrong_owner_is_ignored(self):
        self.data["owner"] = "unrelated"
        self.assertEqual(self.actions.build(self.data, 4001), [])
        self.assertEqual(self.desktop.MergePanel.collect(None, self.data, 4001), [])

    def test_queue_limits_and_active_jobs(self):
        self.data["runs"] = {"project/12/1": {"jobs": [
            {"status": "queued", "created_at": "1970-01-01T00:30:00Z", "run_id": 12,
             "run_attempt": 1, "head_branch": "ci/strix-pr-123-abc"},
            {"status": "in_progress", "started_at": "1970-01-01T00:56:00Z", "run_id": 13},
            {"status": "completed", "run_id": 14},
        ]}}
        meta, queued, running = self.actions.build(self.data, 3600)
        self.assertEqual(meta[2:7], ("30m", "15m", "OK", 1, 1))
        self.assertEqual(queued[4:], ("ci#123", "Queue", 1800, 1, 12, 1))
        self.assertEqual(running[5:7], ("Run", 240))
        self.assertEqual(running[-1], 0)

    def test_warning_kinds_and_history(self):
        self.data["health_runs"] = {"test": {
            "ok": True, "workflows": [
                {"name": "deploy", "id": 1, "state": "active"},
                {"name": "past", "id": 2, "state": "active"},
                {"name": "other", "id": 3, "state": "disabled_manually"},
                {"name": "unknown", "id": 4, "state": "active"}],
            "other_runs": {"1": False, "2": True},
            "runs": [{"name": "test", "id": 15, "conclusion": "failure", "workflow_id": 5},
                     {"name": "lint", "id": 16, "conclusion": "cancelled", "workflow_id": 6}]}}
        self.data["pr_checks"] = {"test#1": {"ok": True, "state": None},
                                  "test#2": {"ok": True, "state": "FAILURE"},
                                  "test#3": {"ok": True, "state": "SUCCESS"}}
        rows = self.actions.build(self.data, 4001)[1:]
        self.assertEqual([r[3] for r in rows if r[0] == "error"], ["Failed", "Failed"])
        self.assertEqual([r[3] for r in rows if r[0] == "warn"],
                         ["Missing", "Cancel", "No runs", "Disabled"])
        self.assertEqual(rows[-2][-1], 1)

    def test_captions_cannot_create_rows(self):
        self.data["pr_checks"] = {"test#1": {"ok": True, "branch": "x\nerror\tfake\x00"}}
        self.actions.publish(self.data, 4002)
        result = (self.root / "actions.tsv").read_text().splitlines()
        self.assertEqual(len(result), 2)
        self.assertEqual(len(result[-1].split("\t")), 8)
        self.assertNotIn("\x00", result[-1])
        self.assertFalse((self.root / "actions.new").exists())

    def test_merge_rollup_and_head_change(self):
        merge = self.desktop.MergePanel
        checks = [{"name": "measure", "conclusion": "SUCCESS"}]
        contexts = {"totalCount": 1, "nodes": checks}
        item = {"headRefOid": "aaaaaaa", "commits": {"nodes": [
            {"commit": {"statusCheckRollup": {"state": "SUCCESS", "contexts": contexts}}}]}}
        self.assertEqual(merge.checks(item, {}), "KPI only")
        checks.extend([{"conclusion": "CANCELLED"}, {"status": "QUEUED"}, {"conclusion": "SKIPPED"}])
        contexts["totalCount"] = 4
        self.assertEqual(merge.checks(item, {}), "1/1/1*")
        cached = {"head": "bbbbbbb", "state": "FAILURE", "ok": True}
        panel = merge.__new__(merge)
        panel.last = {("test", 1): item}
        row = panel.details("test", 1, cached, True)
        self.assertEqual(row[3:5], ("?", "Fail"))
        self.assertEqual(row[-2], "bbbbbbb")

    def test_bounds_keep_the_complete_picture(self):
        bounds = self.desktop.bounds
        root = Mock()
        root.get_width.return_value = 1614
        root.get_height.return_value = 510
        bounds.__globals__["Gdk"] = SimpleNamespace(get_default_root_window=lambda: root)
        deck, repos, actions = bounds([])
        self.assertEqual(deck, (0, 23, 916, 487))
        self.assertEqual(repos, (920, 23, 328, 487))
        self.assertEqual(actions, (1252, 23, 362, 487))
        root.get_width.return_value = 600
        self.assertIsNone(bounds([]))

    def test_tmux_preserves_zoom_and_unmanaged_windows(self):
        output = Mock(return_value="skydive-backlog @4 0 a[panes]\n"
                                  "strix-observe @5 1 b[zoom]\nother @8 0 c[panes]\n"
                                  "strix-observe @6 0 d{side}\n")
        action = self.desktop.side_by_side
        action.__globals__["output"] = output
        self.assertTrue(action())
        self.assertEqual(output.call_count, 2)
        output.assert_called_with("tmux", "select-layout", "-t", "@4", "even-horizontal")

    def test_session_requires_one_matching_remote_display(self):
        def lookup(*args):
            if args[1] == "list-sessions":
                return "1 99\n2 99\n3 98\n"
            return profile[args[2]]
        remote = "Service=xrdp-sesman\nRemote=yes\nType=x11\nState=active\nDisplay="
        profile = {"1": remote + ":0", "2": remote + ":10"}
        session = definitions("start.py", {"session"}, read=lookup, os=SimpleNamespace(getuid=lambda: 99)).session
        self.assertEqual(session(), ("2", ":10"))
        profile["1"] = remote + ":12"
        self.assertIsNone(session())
        profile["2"] = remote.replace("active", "closing") + ":10"
        self.assertEqual(session(), ("1", ":12"))


if __name__ == "__main__":
    unittest.main()
