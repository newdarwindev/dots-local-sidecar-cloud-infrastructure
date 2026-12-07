"""Synthetic configuration fixtures; no Collector instance or secrets."""
import importlib.util
import unittest
from copy import deepcopy
from pathlib import Path

SPEC = importlib.util.spec_from_file_location(
    'mac_native_diagnostic_transport',
    Path(__file__).resolve().parents[2] / 'application-infrastructure' / 'scripts' / 'mac_native_diagnostic_transport.py',
)
POLICY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(POLICY)


def fixture():
    return {
        'exporters': {
            POLICY.RICH: {
                'traces_endpoint': 'https://relay.example.invalid/v1/traces',
                'tls': {'ca_file': 'fixture-ca.pem', 'cert_file': 'fixture-client.pem'},
                'auth': {'authenticator': 'fixture_auth'},
                'sending_queue': {'enabled': True, 'storage': 'file_storage'},
            },
            'debug': {},
        },
        'service': {'pipelines': {
            'traces/native_messages': {'receivers': ['fixture'], 'exporters': [POLICY.RICH]},
            POLICY.PIPELINE: {'processors': ['filter/synthetic'], 'exporters': [POLICY.RICH, 'debug']},
        }},
    }


class TransportTests(unittest.TestCase):
    def test_preserves_config_other_than_wire_split(self):
        config = fixture()
        original = deepcopy(config)
        actual = POLICY.render(config)
        self.assertEqual(config, original)
        split = actual['exporters'].pop(POLICY.DIAGNOSTIC)
        self.assertEqual(split, {**original['exporters'][POLICY.RICH], 'encoding': 'json'})
        route = actual['service']['pipelines'][POLICY.PIPELINE]['exporters']
        self.assertEqual(route, [POLICY.DIAGNOSTIC, 'debug'])
        route[0] = POLICY.RICH
        self.assertEqual(actual, original)

    def test_idempotent(self):
        once = POLICY.render(fixture())
        self.assertEqual(POLICY.render(once), once)

    def test_rejects_conflicting_exporter(self):
        config = fixture()
        config['exporters'][POLICY.DIAGNOSTIC] = {'encoding': 'protobuf'}
        with self.assertRaises(ValueError):
            POLICY.render(config)

    def test_rejects_unexpected_diagnostic_sharing(self):
        config = fixture()
        config['service']['pipelines']['traces/unrelated'] = {'exporters': [POLICY.DIAGNOSTIC]}
        with self.assertRaises(ValueError):
            POLICY.render(config)

    def test_rejects_missing_message_pipeline(self):
        config = fixture()
        del config['service']['pipelines']['traces/native_messages']
        with self.assertRaises(ValueError):
            POLICY.render(config)
