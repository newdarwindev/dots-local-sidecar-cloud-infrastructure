#!/usr/bin/env python3
"""Prove the candidate with disposable keys, no live account or network."""
import base64
import copy
import gzip
import hashlib
import http.client
import json
import os
from pathlib import Path
import queue
import ssl
import subprocess
import tempfile
import unittest

import yaml

import collector_runtime as harness

PATH = '/api/public/otel/v1/traces'
HOST_KEY = 'langfuse.observation.metadata.codex.host'
MARKER = 'private.host_auth'
FAKE_PASSWORD = b'fixture-only-password'
AUTH = 'Basic ' + base64.b64encode(b'fixture:' + FAKE_PASSWORD).decode()
TEMPLATE = (Path(__file__).resolve().parents[1]
            / 'application-infrastructure/lab/strix-direct-route.yaml')


def attr(key, value):
    return {'key': key, 'value': {'stringValue': value}}


def packet():
    """Source-shaped legacy root and child with false host labels at all levels."""
    items = [attr(HOST_KEY, 'claimed-host'), attr(MARKER, 'untrusted-marker')]
    span = {'name': 'Codex Turn', 'traceId': '1' * 32, 'spanId': '2' * 16,
            'startTimeUnixNano': '1796500000000000000', 'endTimeUnixNano': '1796500000001000000',
            'attributes': items + [attr('session.id', 'synthetic-not-in-shared-allowlist'),
                                   attr('langfuse.observation.input', 'SYNTHETIC ONLY')]}
    child = dict(copy.deepcopy(span), spanId='3' * 16, parentSpanId='2' * 16, name='Tool')
    return {'resourceSpans': [{'resource': {'attributes': items + [attr('service.name', 'fixture')]},
                              'scopeSpans': [{'scope': {'name': 'langfuse-sdk', 'attributes': items},
                                              'spans': [span, child]}]}]}


def protobuf_fixture():
    """Encode a minimal authentic OTLP protobuf TraceServiceRequest without an SDK."""
    def vi(n):
        return bytes([n]) if n < 128 else bytes([(n & 127) | 128]) + vi(n >> 7)

    def field(i, value):
        return vi((i << 3) | 2) + vi(len(value)) + value

    def keyval(k, v):
        return field(1, k.encode()) + field(2, field(1, v.encode()))

    fixed = lambda i, n: bytes([(i << 3) | 1]) + n.to_bytes(8, 'little')
    span = field(1, bytes.fromhex('4' * 32)) + field(2, bytes.fromhex('5' * 16))
    span += field(5, b'Codex Turn') + fixed(7, 1796500000000000000) + fixed(8, 1796500000001000000)
    span += field(9, keyval(HOST_KEY, 'claimed-host')) + field(9, keyval(MARKER, 'spoof'))
    return field(1, field(2, field(2, span)))


class StrixRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not Path('/.dockerenv').exists() or set(os.listdir('/sys/class/net')) != {'lo'}:
            raise RuntimeError('Docker network=none only')
        cls.tmp = tempfile.TemporaryDirectory(prefix='strix-route-')
        cls.directory = Path(cls.tmp.name)

        def openssl(*args):
            subprocess.run(['openssl', *args], cwd=cls.directory, check=True, capture_output=True)

        openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', 'ca.key',
                '-out', 'ca.crt', '-days', '1', '-subj', '/CN=disposable-fixture-ca',
                '-addext', 'basicConstraints=critical,CA:true',
                '-addext', 'keyUsage=critical,keyCertSign,cRLSign')
        for serial, name in enumerate(('server', 'strix', 'other'), 1):
            # Both client certificates share the same CA; only one leaf should be trusted.
            ext = cls.directory / (name + '.ext')
            ext.write_text('extendedKeyUsage = ' + ('serverAuth' if name == 'server' else 'clientAuth')
                           + '\nsubjectAltName = IP:127.0.0.1\nsubjectKeyIdentifier = hash\n'
                           + 'authorityKeyIdentifier = keyid:always\nbasicConstraints = critical,CA:false\n')
            openssl('req', '-newkey', 'rsa:2048', '-nodes', '-out', name + '.csr',
                    '-keyout', name + '.key', '-subj', '/CN=' + name)
            openssl('x509', '-req', '-in', name + '.csr', '-CA', 'ca.crt', '-CAkey', 'ca.key',
                    '-out', name + '.crt', '-days', '1', '-set_serial', str(serial),
                    '-extfile', ext.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def setUp(self):
        # Reuse the standard Docker-only test fake sink, not a production receiver.
        self.capture_fixture = harness.RuntimeTests(methodName='test_mtls_and_tls13_required')
        fixture = self.capture_fixture
        fixture.directory = self.directory
        # The capture fixture uses trusted.crt for its TLS listener and otherwise runs offline.
        for suffix in ('.crt', '.key'):
            (self.directory / ('trusted' + suffix)).write_bytes(
                (self.directory / ('server' + suffix)).read_bytes())
        fixture.setUp()
        self.addCleanup(fixture.tearDown)
        handler = fixture.server.RequestHandlerClass
        original_post = handler.do_POST

        def controlled_post(request):
            if self.sink_result == 'disconnect':
                request.rfile.read(int(request.headers['Content-Length']))
                fixture.received.put(('disconnected', {}, {}))
                request.close_connection = True
                return
            if self.sink_result == 'partial':
                payload = request.rfile.read(int(request.headers['Content-Length']))
                if request.headers.get('Content-Encoding') == 'gzip':
                    payload = gzip.decompress(payload)
                envelope = json.loads(payload)
                spans = envelope['resourceSpans'][0]['scopeSpans'][0]['spans']
                self.sink_accepted.extend(span['spanId'] for span in spans if not span.get('parentSpanId'))
                fixture.received.put((request.path, dict(request.headers), envelope))
                payload = json.dumps({'partialSuccess': {'rejectedSpans': '1',
                                                          'errorMessage': 'synthetic rejected child'}}).encode()
                request.send_response(200)
                request.send_header('Content-Type', 'application/json')
                request.send_header('Content-Length', str(len(payload)))
                request.end_headers()
                request.wfile.write(payload)
                return
            original_post(request)

        self.sink_result = 'success'
        self.sink_accepted = []
        handler.do_POST = controlled_post
        self.listen = harness.port()
        config = yaml.safe_load(TEMPLATE.read_text())
        proto = config['receivers']['otlp/strix']['protocols']['http']
        proto['endpoint'] = f'127.0.0.1:{self.listen}'
        proto['tls'].update(cert_file=str(self.directory / 'server.crt'),
                            key_file=str(self.directory / 'server.key'),
                            client_ca_file=str(self.directory / 'strix.crt'))
        exporter = config['exporters']['otlphttp/strix-project']
        exporter['traces_endpoint'] = f'https://127.0.0.1:{fixture.server.server_port}{PATH}'
        exporter['tls']['ca_file'] = str(self.directory / 'ca.crt')
        config_path = self.directory / 'route.yaml'
        config_path.write_text(yaml.safe_dump(config))
        digest = base64.b64encode(hashlib.sha1(FAKE_PASSWORD, usedforsecurity=False).digest()).decode()
        env = dict(os.environ, STRIX_INTAKE_HTPASSWD='fixture:{SHA}' + digest,
                   STRIX_UPSTREAM_AUTH='Basic FIXTURE_UPSTREAM_ONLY')
        log = (self.directory / 'route.log').open('w')
        self.addCleanup(log.close)
        self.proc = subprocess.Popen(['otelcol-contrib', '--config', str(config_path)],
                                     env=env, stdout=log, stderr=log)
        self.addCleanup(self.stop)
        import time
        last_error = 'unexpected HTTP status'
        for _ in range(35):
            try:
                if self.request(path='/readiness', body=b'') == 404:
                    break
            except (OSError, http.client.HTTPException) as exc:
                last_error = repr(exc)
                time.sleep(.1)
        else:
            self.fail(last_error + '\n' + (self.directory / 'route.log').read_text())

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=5)

    def request(self, *, who='strix', path=PATH, body=None, mime='application/json',
                auth=AUTH, zipped=False):
        tls = ssl.create_default_context(cafile=str(self.directory / 'ca.crt'))
        if who:
            tls.load_cert_chain(self.directory / (who + '.crt'), self.directory / (who + '.key'))
        conn = http.client.HTTPSConnection('127.0.0.1', self.listen, context=tls, timeout=6)
        headers = {'Content-Type': mime}
        if auth:
            headers['Authorization'] = auth
        data = json.dumps(packet()).encode() if body is None else body
        if zipped:
            headers['Content-Encoding'] = 'gzip'
            data = gzip.compress(data)
        try:
            conn.request('POST', path, data, headers)
            response = conn.getresponse()
            self.last_response = response.read()
            return response.status
        finally:
            conn.close()

    def captured(self):
        path, headers, body = self.capture_fixture.received.get(timeout=2)
        self.assertEqual(path, PATH)
        self.assertEqual(headers['Authorization'], 'Basic FIXTURE_UPSTREAM_ONLY')
        self.assertEqual(headers['X-Langfuse-Ingestion-Version'], '4')
        return body

    def no_capture(self):
        with self.assertRaises(queue.Empty):
            self.capture_fixture.received.get(timeout=.2)

    def test_preserves_json_and_replaces_host_on_root_and_child(self):
        self.assertEqual(self.request(zipped=True), 200)
        expected = packet()
        for resource in expected['resourceSpans']:
            resource['resource']['attributes'] = [attr('service.name', 'fixture')]
            for scope in resource['scopeSpans']:
                scope['scope'].pop('attributes')
                for span in scope['spans']:
                    span['attributes'] = [a for a in span['attributes'] if a['key'] not in (HOST_KEY, MARKER)]
                    span['attributes'].append(attr(HOST_KEY, 'kali-strix1'))
        def canonicalize_spans(envelope):
            for resource in envelope['resourceSpans']:
                for scope in resource['scopeSpans']:
                    for span in scope['spans']:
                        if span.get('status') == {}:
                            span.pop('status')
                        span['attributes'].sort(key=lambda a: a['key'])
            return envelope

        self.maxDiff = None  # All data in this comparison is synthetic.
        self.assertEqual(canonicalize_spans(self.captured()), canonicalize_spans(expected))
        self.no_capture()

    def test_accepts_gzip_protobuf_and_preserves_ids(self):
        self.assertEqual(self.request(body=protobuf_fixture(), mime='application/x-protobuf', zipped=True), 200)
        span = self.captured()['resourceSpans'][0]['scopeSpans'][0]['spans'][0]
        self.assertEqual((span['traceId'], span['spanId'], span['name']), ('4' * 32, '5' * 16, 'Codex Turn'))
        self.assertEqual(span['attributes'], [attr(HOST_KEY, 'kali-strix1')])
        self.no_capture()

    def test_wrong_client_or_missing_project_auth_never_reaches_sink(self):
        for who in ('other', None):
            with self.subTest(who=who), self.assertRaises((OSError, http.client.HTTPException)):
                self.request(who=who)
        for auth in (None, 'Basic aW52YWxpZDppbnZhbGlk'):
            self.assertEqual(self.request(auth=auth), 401)
        self.assertEqual(self.request(path='/api/public/media'), 404)
        self.assertEqual(self.request(path='/v1/traces'), 404)
        self.no_capture()

    def test_partial_success_cannot_establish_full_delivery(self):
        self.sink_result = 'partial'
        self.assertEqual(self.request(), 200)
        relay_receipt = json.loads(self.last_response)
        # This version's receiver does not relay the downstream rejection count.
        self.assertFalse(relay_receipt.get('partialSuccess', {}).get('rejectedSpans'))
        sent = self.captured()['resourceSpans'][0]['scopeSpans'][0]['spans']
        self.assertEqual([span['spanId'] for span in sent], ['2' * 16, '3' * 16])
        self.assertEqual(self.sink_accepted, ['2' * 16])
        self.no_capture()
        print('LIMITATION VERIFIED: Collector returned clean HTTP 200 after one child was rejected.',
              flush=True)

    def test_lost_response_does_not_replay_in_collector(self):
        self.sink_result = 'disconnect'
        self.assertGreaterEqual(self.request(), 400)
        self.assertEqual(self.capture_fixture.received.get(timeout=2)[0], 'disconnected')
        self.no_capture()


if __name__ == '__main__':
    unittest.main(verbosity=2)
