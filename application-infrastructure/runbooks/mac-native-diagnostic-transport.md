# macOS native diagnostics: preserve authenticated host attribution

A relay that adds host identity at its OTLP/HTTP JSON boundary does not
necessarily perform the same projection on protobuf. Use the dedicated
`otlphttp/mac_native_diagnostic_json` exporter for
`traces/native_diagnostic` only. Keep `traces/native_messages` on
`otlphttp/rich`. The dedicated exporter copies the existing exporter
configuration and changes only wire encoding. In particular, the destination,
mTLS, project authentication, filters, and queue settings are not replaced.
The new exporter has a separate component ID: no pending queue is read, moved,
replayed or removed by this change.

The [pure renderer](../scripts/mac_native_diagnostic_transport.py) takes an
already-loaded configuration and returns a separate candidate. It does not
read files, write configuration, print a candidate, enroll a source, or restart
a service. Test the transform using the committed synthetic fixtures in the
Docker application validation scope. Do not feed installed configuration to
public CI, log candidate contents, or check them into Git.

For any separately approved activation, compare the candidate against the
private installed revision and confirm that only the exporter declaration and
the diagnostics route changed. Keep the exact prior revision available for
rollback. Use one isolated, approved diagnostic control and independently
verify the exact trace and host shown at the backend and monitor; verify the
message route was not switched. A rendered config or HTTP success alone does
not prove attribution or delivery.
