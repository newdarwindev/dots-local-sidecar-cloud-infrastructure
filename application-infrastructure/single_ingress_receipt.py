"""Synthetic-only acceptance oracle for approved telemetry cutover fixtures.

This module never connects to a receiver, forwards data, or loads credentials.
"""
from collections import Counter
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Observation:
    project: str
    environment: str
    trace_id: str
    span_id: str
    parent_span_id: str
    host: str
    route: str
    lane: str
    start_ns: int


@dataclass(frozen=True)
class Attempt:
    outcome: str
    rejected_spans: int = 0


def recovery_action(attempt, persisted, original, *, backend_idempotence_verified=False):
    """Return the safest next action; HTTP success alone is never persistence."""
    if type(attempt.rejected_spans) is not int or attempt.rejected_spans < 0:
        raise ValueError("invalid partial-success count")
    if attempt.outcome not in {"accepted", "no_ack", "not_sent", "refused"}:
        raise ValueError("unknown outcome")
    validate(original)
    if persisted:
        validate(persisted)
    if attempt.rejected_spans:
        return "reconcile_partial_no_batch_retry"
    if persisted:
        return "settle" if Counter(persisted) == Counter(original) else "hold_mismatch"
    if attempt.outcome == "not_sent":
        return "send_original"
    if attempt.outcome == "no_ack" and backend_idempotence_verified:
        return "retry_same_identity"
    if attempt.outcome == "refused":
        return "hold_rejected"
    return "hold_unknown"


def validate(rows):
    for row in rows:
        if (
            not re.fullmatch(r"[0-9a-f]{32}", row.trace_id)
            or not re.fullmatch(r"[0-9a-f]{16}", row.span_id)
            or row.trace_id == "0" * 32
            or row.span_id == "0" * 16
            or (row.parent_span_id and not re.fullmatch(r"[0-9a-f]{16}", row.parent_span_id))
            or row.span_id == row.parent_span_id
            or type(row.start_ns) is not int or row.start_ns < 1
            or row.lane not in {"conversation", "diagnostic"}
            or not all(re.fullmatch(r"[A-Za-z0-9._-]{1,100}", text) for text in
                       (row.project, row.environment, row.host, row.route))
        ):
            raise ValueError("invalid or unattributed observation")


def reconcile(expected, observed, denied_ids):
    """Assess stored rows from an independent observer, including duplicates.

    The observer must query all applicable sinks, including legacy destinations,
    and must not deduplicate its result before passing it to this function.
    """
    validate(expected)
    validate(observed)
    def identity(row):
        return (row.trace_id, row.span_id)
    expected_ids = Counter(map(identity, expected))
    observed_ids = Counter(map(identity, observed))
    if not expected or any(n != 1 for n in expected_ids.values()):
        raise ValueError("expected manifest must be nonempty and unique")
    if expected_ids.keys() & set(denied_ids):
        raise ValueError("denied and expected sets overlap")
    project_lanes = {lane: {r.project for r in expected if r.lane == lane}
                     for lane in ("conversation", "diagnostic")}
    if project_lanes["conversation"] & project_lanes["diagnostic"]:
        raise ValueError("expected manifest must separate project lanes")
    if len({(r.host, r.route) for r in expected}) != 1:
        raise ValueError("expected manifest must pin a single host and route")
    want, actual = Counter(expected), Counter(observed)
    return {
        "missing_rows": sum((want - actual).values()),
        "unexpected_rows": sum((actual - want).values()),
        "duplicate_ids": sum(n - 1 for n in observed_ids.values() if n > 1),
        "denied_rows": sum(observed_ids[k] for k in set(denied_ids)),
        "pass": actual == want,
    }
