# Isolated Strix direct-route candidate

This is a synthetic validation fixture, not a deployable release or a permission
grant. It is intentionally not referenced by any cluster values, startup script,
workflow, or source enrollment configuration.

The standard Collector accepts OTLP/HTTP traces on the existing SDK path. It
requires TLS 1.3, a trust store containing only the specific Strix client leaf
certificate, and existing project-equivalent Basic authentication. Never
substitute a shared CA for the client leaf. The stage tests use an unrelated,
disposable CA and credentials. They verify that a second client cert issued
by the same CA is insufficient. Use exact server hostname verification and
trust when qualifying any future host.

A dedicated, traces-only pipeline sets the top-level Langfuse observation
metadata host on every span. It strips client-supplied copies of that metadata
at resource/scope level and strips the internal marker everywhere. It does not
change the shared enrollment policy. Apart from these keys, the candidate
preserves the producer's payload; this does not independently establish that
every legacy producer record was permitted under current privacy consent.

The exporter has no retry or asynchronous queue. A successful downstream
HTTP response is not proof of storage; on a lost or partial response the
sender's write outcome is unknown. Before retrying, reconcile the exact
trace and observation IDs against sender and ingress attempts and independent
storage readback. Do not replay a live queue merely to prove that the route works. The pinned Collector can acknowledge HTTP 200 without forwarding a
downstream partial-rejection count. Treat the synthetic root-only acceptance
as incomplete, never as verified delivery. The installed Stop hook and queue
scanner must be checked separately for receipt and retry behavior.

## Verification and cutover gates

- Run the committed Docker validation (application bundle). This uses a
  network-disabled container and local synthetic sink, no live credentials.
- Verify the installed Codex Stop hook and scanner with a synthetic fixture in
  a disposable home. Confirm HTTP encoding, project binding, stable IDs,
  failure semantics, and one active path, including any directory overrides.
- Verify media separately if in scope: the candidate refuses non-trace paths.
  Do not globally change the producer base URL if it also needs the existing
  media API; preserve the approved media path independently.
- Require reviewed consent and admission parity for the intended Strix producer;
  compare applicable payload classes without moving real trace content.
  Require explicit approval before deploying or updating live configuration.
- After an approved bounded cutover, verify the exact fresh root observation in
  storage and in Kali-6 Langfuse Monitor's Host column. A graph label, an HTTP
  acknowledgment or a synthetic capture is not that evidence. Check old-route
  attempts independently; a collapsed logical row does not prove one attempt.
- Retain the old configuration as a rollback option. On wrong attribution,
  loss, accidental duplicate, or privacy drift, stop and restore the prior
  route without automatically replaying attempted writes.
