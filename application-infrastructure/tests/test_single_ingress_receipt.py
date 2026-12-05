"""Only synthetic readback receipts; do not execute outside Docker validation."""
from dataclasses import replace
import importlib.util
from pathlib import Path
import unittest

SPEC = importlib.util.spec_from_file_location(
    "single_ingress_receipt", Path(__file__).resolve().parents[1] / "single_ingress_receipt.py")
M = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(M)
A = M.Observation("fixture-conversations", "fixture-conversation", "a" * 32,
                  "1" * 16, "", "fixture-host", "fixture-ingress-v1", "conversation", 1)
B = replace(A, span_id="2" * 16, parent_span_id=A.span_id, start_ns=2)
C = replace(A, project="fixture-diagnostics", environment="fixture-diagnostic",
            trace_id="b" * 32, lane="diagnostic")
EXPECTED = (A, B, C)


class VerifiedIngressReceiptTests(unittest.TestCase):
    def assert_hold(self, observed):
        self.assertFalse(M.reconcile(EXPECTED, observed, set())["pass"])

    def test_complete_manifest(self):
        self.assertTrue(M.reconcile(EXPECTED, (C, A, B), set())["pass"])

    def test_lone_root_never_proves_turn(self):
        self.assert_hold((A, C))

    def test_wrong_host_route_environment_project_or_parent(self):
        for changes in ({"host": "wrong"}, {"route": "legacy"}, {"environment": "default"},
                        {"project": C.project}, {"parent_span_id": ""}, {"start_ns": 10}):
            with self.subTest(changes=changes):
                self.assert_hold((A, replace(B, **changes), C))

    def test_missing_host_does_not_pass(self):
        with self.assertRaises(ValueError):
            M.reconcile(EXPECTED, (replace(A, host=""), B, C), set())

    def test_physical_duplicates_and_rejected_sender_are_detected(self):
        denied = replace(C, trace_id="c" * 32)
        result = M.reconcile(EXPECTED, (*EXPECTED, B, denied), {(denied.trace_id, denied.span_id)})
        self.assertFalse(result["pass"])
        self.assertEqual((result["duplicate_ids"], result["denied_rows"]), (1, 1))

    def test_expected_manifest_cannot_mix_hosts_or_projects_or_routes(self):
        for c in (replace(C, host="other"), replace(C, route="other"), replace(C, project=A.project)):
            with self.subTest(c=c), self.assertRaises(ValueError):
                M.reconcile((A, B, c), (), set())

    def test_ack_and_lost_reply_only_settle_on_exact_readback(self):
        for outcome in ("accepted", "no_ack"):
            with self.subTest(outcome=outcome):
                attempt = M.Attempt(outcome)
                self.assertEqual(M.recovery_action(attempt, (), EXPECTED), "hold_unknown")
                self.assertEqual(M.recovery_action(attempt, (A,), EXPECTED), "hold_mismatch")
                self.assertEqual(M.recovery_action(attempt, EXPECTED, EXPECTED), "settle")

    def test_partial_success_never_triggers_whole_batch_retry(self):
        self.assertEqual(M.recovery_action(M.Attempt("accepted", 1), (A,), EXPECTED,
                                          backend_idempotence_verified=True),
                         "reconcile_partial_no_batch_retry")

    def test_retry_only_with_proof(self):
        self.assertEqual(M.recovery_action(M.Attempt("not_sent"), (), EXPECTED), "send_original")
        self.assertEqual(M.recovery_action(M.Attempt("no_ack"), (), EXPECTED,
                                          backend_idempotence_verified=True), "retry_same_identity")
