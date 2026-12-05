"""Device discovery, consent, TLS exchange and retained trust over real loopback sockets."""
from pathlib import Path
import socket
import ssl
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'app'))
import peer_transport_wire as wire
from peer_transport import PeerNode


class TransportTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def node(self, name, **kwargs):
        node = PeerNode(self.directory / name, host='127.0.0.1', port=0, name=name,
                        interval=kwargs.pop('interval', 60), discovery=kwargs.pop('discovery', False),
                        **kwargs).start()
        self.addCleanup(node.stop)
        return node

    def wait_for(self, probe, timeout=10):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            result = probe()
            if result:
                return result
            time.sleep(0.08)
        self.fail('Timed out waiting for ' + repr(probe))

    def pair(self, first, second):
        first.nearby_open()
        second.nearby_open()
        choice = first.nearby_lookup(second.status()['address'])['devices'][0]
        outgoing = first.nearby_request(choice['peer_id'])['request']
        incoming = second.nearby_poll()['request']
        self.assertEqual(outgoing['number'], incoming['number'])
        self.assertFalse(incoming['approved'])
        self.assertEqual(first.peers(), [])
        self.assertEqual(second.peers(), [])
        second.nearby_approve(incoming['id'])
        first.nearby_poll()
        self.assertEqual(len(first.peers()), 1)
        self.assertEqual(len(second.peers()), 1)
        first.nearby_close()
        second.nearby_close()
        return choice['peer_id']

    def test_pair_exchange_restart_address_change_and_forget(self):
        calls = []
        def handle(peer_id, op, payload):
            calls.append((peer_id, op, payload))
            return {'offered': ['Training']}
        a = self.node('laptop')
        b = self.node('phone', handler=handle)
        b_id = self.pair(a, b)
        request = {'dataset': 'workbook-id'}
        self.assertEqual(a.remote(b_id, 'snapshot', request), {'offered': ['Training']})
        self.assertEqual(calls, [(a.status()['peer_id'], 'snapshot', request)])
        self.assertGreater(b.status()['last_sync'], 0)
        b.stop()
        with self.assertRaises(OSError):
            a.remote(b_id, 'catalog')
        reopened = self.node('phone', handler=handle)
        self.assertEqual(reopened.status()['peer_id'], b_id)
        a._sighting(b_id, reopened.status()['address'])
        self.assertEqual(a.remote(b_id, 'exchange', request), {'offered': ['Training']})
        self.assertEqual(a.peers()[0]['address'], reopened.status()['address'])
        reopened.forget(a.status()['peer_id'])
        with self.assertRaisesRegex(ValueError, 'Pair these devices'):
            a.remote(b_id, 'snapshot', request)
        self.assertEqual(len(calls), 2)

    def test_discovery_and_background_exchange_without_open_pairing_window(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind(('127.0.0.1', 0))
            udp_port = probe.getsockname()[1]
        with patch.object(wire, 'DISCOVERY_PORT', udp_port):
            received = []
            a = self.node('desktop', discovery=True, interval=0.25)
            b = self.node('mobile', discovery=True, handler=lambda peer, op, p: received.append(op) or {})
            a.nearby_open()
            b.nearby_open()
            devices = self.wait_for(lambda: a.nearby_poll()['devices'])
            a.nearby_request(devices[0]['peer_id'])
            b.nearby_approve(b.nearby_poll()['request']['id'])
            a.nearby_poll()
            a.nearby_close()
            b.nearby_close()
            a.sync_peer = lambda peer: a.remote(peer, 'catalog')
            a.wake()
            self.wait_for(lambda: a.status()['last_sync'])
            self.assertIn('catalog', received)
            b.stop()
            a.stop()

    def test_pinned_endpoint_and_isolated_protocol(self):
        a = self.node('desktop')
        b = self.node('phone', handler=lambda *_: self.fail('unauthorized request'))
        with self.assertRaises(ValueError):
            wire.call(b.status()['address'], '0' * 64, {'op': 'catalog', 'protocol': 1}, {})
        with self.assertRaisesRegex(ValueError, 'Pair these devices'):
            wire.call(b.status()['address'], b.status()['peer_id'],
                      {'op': 'catalog', 'protocol': 1, 'id': a.status()['peer_id'],
                       'token': '0' * 64}, {})
        host, port = wire.parse_address(b.status()['address'])
        # A different app's public pairing hello must not return even a device label.
        b.nearby_open()
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        with socket.create_connection((host, port), timeout=3) as raw:
            with context.wrap_socket(raw, server_hostname=host) as stream:
                wire.write(stream, {'v': 1, 'op': 'nearby_hello'})
                self.assertIn('error', wire.read(stream))

if __name__ == '__main__':
    unittest.main()
