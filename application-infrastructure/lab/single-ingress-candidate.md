# Single authenticated telemetry ingress: isolated acceptance candidate

This is a synthetic acceptance slice for TEL-01, TEL-03, TEL-05 through TEL-07.
It does not install a collector, start services, open a port, enroll a source,
retrieve a secret or change any existing receiver. It is not a release or evidence
that a live route works.

## Deployment design under review

- Select one administratively managed on-device Collector, one authenticated
  upstream hop, and a dedicated receiver that can authenticate only its approved
  device identity. Do not assign host names from IP addresses, caller attributes,
  scope names, generic CA validity, or a shared project key. A stock receiver
  limited to a narrowly scoped client CA is suitable only if issuance, rotation
  and revocation enforce one enrolled producer identity; otherwise use an
  approved identity-aware ingress in front of the Collector.
- Let approved native producers and a bounded durable conversation enqueue
  path submit locally. Keep one conversation writer per original turn; capture
  through both native and plugin producers must not create a second writer.
  Keep conversation state, admission, privacy and content filtering unchanged.
  The private upstream ingress owns route and host labels; stamp them after
  privacy transforms and before export. Reuse separate project credentials and
  separate routing pipelines for diagnostics and approved conversations.
- Suppress caller-supplied host, route and project claims. Refuse unknown
  identities, wrong routes and unsupported encodings; no pass-through. Exercise
  actual JSON, protobuf, optional gzip, partial-success responses and batching
  limits against the pinned supported receiver before enabling any source.
  The acceptance oracle does not implement or certify these codecs.
- The shared transport is not a shared retention policy. Media/object-storage
  uploads are a separate protocol and excluded. They must be denied on this
  pilot, with zero media API/object-store calls verified. A later media lane
  needs its own explicit approval and independent checksum readback.
- Keep the old queue, receipt and rollback material intact. Freeze new admission
  to the old writer, reconcile uncertain deliveries, then switch a single
  disposable producer, preserving original IDs/time. Never copy real context
  into the fixture. Prevent direct export from managed sources and isolate CI
  guests before calling the route exclusive. No changes to other producers.

## Independent acceptance

Use the existing Docker-only, outbound-denied validation surface and a synthetic
manifest. Exercise CLI, Desktop/app-server and deferred queue separately. For
every authorized case, join exact project, environment, trace/span/parent,
timestamp, host, route and lane. Query all applicable sinks, including the old
route. Preserve physical row multiplicity and run one denied control for wrong
certificate, caller tag, old route, other lane, and guest. Missing child, wrong
route, duplicate and denied persisted rows are failures, even if the turn root
or HTTP success is present. Require the privacy canary to be absent.

On retry, separate locally queued, HTTP accepted, partially accepted,
independently persisted and unknown. A lost reply is not permission to resend:
reconcile the same IDs and either prove safe replay semantics or retain Unknown.
A response reporting rejected spans requires per-record reconciliation; never
retry the whole partial-success batch. Keep backlog and rollback receipts.
Exercise process death and startup independently of host power loss. Only a
future authorized receiver/backend qualification can prove those runtime claims.

The synthetic receipt oracle is wired into the existing application test
discovery. Run the documented `sh validation/run.sh application` using an
already available Docker engine. Never enable paused CI or start a daemon for
this slice. Passing these tests proves receipt decisions on fixtures, not mTLS,
queue persistence, cutover, or any live sender.
