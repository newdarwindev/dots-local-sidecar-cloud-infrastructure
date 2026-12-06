# Strix trace-only route: admission parity gate

Status: source comparison, not installed parity, consent, or authorization to switch routes. The direct-route fixture remains isolated. See [TEL-02 and TEL-03](../../specs/product/native-agent-telemetry.md).

## Compare three boundaries separately

1. **Producer selection:** determine the installed writer revision, the effective non-secret selector and configuration precedence, whether Stop and queue scanner share that selector, and whether any optional native writer overlaps. Record only selector category and a policy revision/digest, never session IDs or settings values. Source-level enablement and finished-turn deduplication are not consent. Approval for one existing writer is not approval for all future sessions.
2. **Ingress admission and projection:** the checked-in [conversation renderer](../conversation_policy.py) requires explicit session enrollment and original-start cutoff, gives denials precedence, has no wildcard/backfill, checks shape and event/link behavior, projects attributes and strips or excludes unsupported content. This is a reusable qualification reference, not proof of the installed selector. The [diagnostic collector](../values/collector.yaml) separately drops events/links and removes arbitrary fields; neither is equivalent to the [direct route](strix-direct-route.yaml), which stamps verified host attribution and otherwise passes content. Do not qualify diagnostics, rich conversation or native messages by borrowing acceptance from another lane.
3. **Media:** the reviewed producer source wires one base URL to both the explicit OTLP trace exporter and the Langfuse SDK that owns media uploads. Do not change that global base URL. Any future opt-in trace-specific URL must leave media on its existing approved endpoint, authentication, project and TLS policy. Treat a new or legacy media transfer as separately authorized; the fixture must make zero media API/object-store calls and never forward media through the trace-only Collector.

## Smallest meaningful negative comparison

Using only disposable synthetic data, compare the existing reviewed admission contract and the direct candidate using the same invented IDs and original timestamps. Model one expected authorized text root, an unenrolled twin, an enrolled pre-cutoff twin, an enrolled-and-denied twin, and a separately identified span carrying a harmless invented extra field/event. Assert physical output by trace and span ID: only the authorized root is eligible, and unauthorized rows and the extra field/event must not survive the reviewed projection. Test the matching retry does not create a second physical write. An attribute-only direct-route transformation cannot itself meet these checks. Test such a gap against a synthetic sink only, not against a real legacy writer, queue or backend. An HTTP 200 is never a substitute for that comparison; the current fixture demonstrates an acknowledged batch with an independently missing child.

Before a future host check, ask the authorized host owner to confirm a sanitized manifest containing the installed writer revision, configured selector class and policy digest, one-writer status, and whether media and traces share an origin. If the selector or authority cannot be mapped to the reviewed source, mark admission parity blocked; do not read transcripts, enumerate enrolled IDs, activate capture, or send a live probe.

## Executable ingress control

`validation/conversation_runtime.py::ConversationTests.test_strix_projected_ingress_mixed_exact_ids`
submits a single invented mixed batch to the existing exact-version Collector
conversation renderer and uses its downstream file, not its HTTP status, as
the oracle for projected physical IDs and attributes. It exercises the cutoff
at the recorded **span start**, not trusted original **session start**.
An unlisted fork and mismatched thread claims are withheld; this test does not
prove source enrollment, or establish the lineage of an enrolled UUID. The
direct-route fixture is unchanged; the projection is not connected to it.
Use the existing Docker-only application scope when that sandbox is available.
