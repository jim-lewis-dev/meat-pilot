# Adapted from jim-lewis-dev/flow, copyright (c) 2026 Jim Lewis. MIT license (see LICENSE).
"""Authenticated LAN transport for a device pairing catalog and JSON workbook operations."""
from __future__ import annotations

from contextlib import closing, contextmanager
import fcntl
import hmac
import json
import logging
import os
from pathlib import Path
import socket
import sqlite3
import ssl
import subprocess
import tempfile
import threading
import time

import peer_transport_wire as wire
from peer_transport_pairing import NearbyPairing, _get as _near_get, _set as _near_set


_OPERATIONS = frozenset(('catalog', 'snapshot', 'exchange'))


def default_config_dir():
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'meat-pilot' / 'peers'


def _name(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 200 or any(ord(ch) < 32 for ch in value):
        raise ValueError('Choose a short, nonempty display name.')
    return value.strip()


def _desktop_cert(cert, key):
    try:
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'ec', '-pkeyopt',
                        'ec_paramgen_curve:prime256v1', '-nodes', '-sha256', '-days', '3650',
                        '-subj', '/CN=Meat Pilot peer', '-keyout', str(key), '-out', str(cert)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError('Install OpenSSL to create this device identity, then start sharing again.') from exc


def _state(db, key, value=None):
    if value is not None:
        db.execute('INSERT OR REPLACE INTO meta VALUES (?,?)', (key, str(value)))
    row = db.execute('SELECT value FROM meta WHERE key=?', (key,)).fetchone()
    return row[0] if row else ''


def _now():
    return int(time.time())


class PeerNode(NearbyPairing):
    def __init__(self, config_dir=None, *, name=None, host='0.0.0.0', port=wire.PORT,
                 discovery=True, interval=10, cert_factory=None, handler=None, sync_peer=None):
        self.directory = Path(config_dir or default_config_dir()).expanduser().resolve()
        self.host, self.port = host, port
        self.handler = handler
        self.sync_peer = sync_peer
        self._wake = threading.Event()
        self.discovery, self.interval = discovery, max(float(interval), 0.2)
        self.cert_factory = cert_factory or _desktop_cert
        self.default_name = _name(name or socket.gethostname() or 'Meat Pilot device')
        self._life = threading.RLock()
        self._sync_lock = threading.Lock()
        self._started = False
        self._listener = self._owner = self._monitor = self._discovery = None
        self._addresses = None
        self._identity = None
        self._stopped = threading.Event()
        self._initialize()

    @contextmanager
    def _db(self):
        with closing(sqlite3.connect(self.directory / 'devices.sqlite3', timeout=10)) as db:
            db.row_factory = sqlite3.Row
            with db:
                yield db

    def _initialize(self):
        self.directory.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.directory, 0o700)
        with self._db() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS peers(id TEXT PRIMARY KEY, name TEXT NOT NULL,
                    address TEXT NOT NULL, token TEXT NOT NULL, seen INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS sightings(id TEXT PRIMARY KEY,address TEXT NOT NULL,seen INTEGER NOT NULL);
            ''')
            db.execute('INSERT OR IGNORE INTO meta VALUES (?,?)', ('name', self.default_name))
        os.chmod(self.directory / 'devices.sqlite3', 0o600)

    def _cert(self):
        cert, key = (self.directory / 'device-cert.pem', self.directory / 'device-key.pem')
        # A follower may need the identity even while another process owns the listener.
        with (self.directory / 'identity.lock').open('a+b') as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not cert.exists() and not key.exists():
                with tempfile.TemporaryDirectory(dir=self.directory) as tmp:
                    c, k = Path(tmp) / cert.name, Path(tmp) / key.name
                    self.cert_factory(c, k)
                    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
                    context.load_cert_chain(c, k)
                    k.chmod(0o600)
                    os.replace(k, key)
                    os.replace(c, cert)
            if not cert.is_file() or not key.is_file():
                raise ValueError('The saved device identity is incomplete. Restore the original key and certificate.')
            identity = wire.pin(ssl.PEM_cert_to_DER_cert(cert.read_text(encoding='ascii')))
            with self._db() as db:
                previous = _state(db, 'identity')
                if previous and not hmac.compare_digest(identity, previous):
                    raise ValueError('The device certificate changed. Restore the original device identity.')
                if not previous:
                    _state(db, 'identity', identity)
        self._identity = identity
        return cert, key

    def _acquire(self):
        owner = (self.directory / 'listener.lock').open('a+b')
        try:
            try:
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                owner.close()
                return
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(self.directory / 'device-cert.pem', self.directory / 'device-key.pem')
            listener = wire.Listener(self.host, self.port, context, self._handle)
            try:
                with self._db() as db:
                    self._addresses = [wire.address(ip, listener.port) for ip in wire.lan_hosts(self.host)]
                    _state(db, 'address', next(iter(self._addresses), ''))
                    _state(db, 'addresses', json.dumps(self._addresses))
                    _state(db, 'port', listener.port)
                    _state(db, 'nearby_listener', 1)
                    _state(db, 'discovery_error', '')
                listener.thread.start()
            except BaseException:
                listener.socket.close()
                raise
            self._listener, self._owner = listener, owner
            if self.discovery:
                self._discovery = threading.Thread(target=self._beacons, args=(self._stopped, listener.port),
                                                   name='meat-pilot-discovery', daemon=True)
                self._discovery.start()
        except BaseException:
            owner.close()
            raise

    def start(self):
        with self._life:
            if self._started:
                return self
            self._cert()
            self._stopped = threading.Event()
            self._acquire()
            self._started = True
            self._monitor = threading.Thread(target=self._run, args=(self._stopped,),
                                             name='meat-pilot-peer-service', daemon=True)
            self._monitor.start()
            return self

    def stop(self):
        with self._life:
            if not self._started:
                return
            self._started = False
            self._stopped.set()
            if self._listener:
                self._listener.close()
                self._listener = None
            if self._owner:
                self._owner.close()
                self._owner = None
            monitor, discovery = self._monitor, self._discovery
            self._monitor = self._discovery = None
        for thread in (monitor, discovery):
            if thread:
                thread.join(timeout=1)

    def _run(self, stop):
        due = time.monotonic()
        while not stop.wait(min(0.5, self.interval)):
            try:
                if self._wake.is_set():
                    self._wake.clear()
                    due = time.monotonic()
                with self._life:
                    if stop.is_set():
                        return
                    if self._owner is None:
                        self._acquire()
                    owner = self._owner is not None
                    if owner and time.monotonic() >= due:
                        endpoints = [wire.address(ip, self._listener.port) for ip in wire.lan_hosts(self.host)]
                        if endpoints != self._addresses:
                            with self._db() as db:
                                _state(db, 'address', next(iter(endpoints), ''))
                                _state(db, 'addresses', json.dumps(endpoints))
                            self._addresses = endpoints
                if owner and time.monotonic() >= due:
                    self._sync_active(stop)
                    due = time.monotonic() + self.interval
            except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
                if stop.is_set():
                    return
                self._error(str(exc))
                due = time.monotonic() + self.interval

    def _error(self, message):
        with self._db() as db:
            _state(db, 'error', message[:500])

    def _beacons(self, stop, port):
        while not stop.is_set():
            try:
                wire.discover(stop, self._identity, port, self._sighting,
                              interface=self.host, on_status=self._discovery_status)
            except Exception as exc:
                # A stopped worker must not reopen device settings during teardown.
                if stop.is_set():
                    return
                # Binding or receiving failed. Preserve the TCP listener and retry UDP.
                logging.getLogger(__name__).warning('UDP discovery: %s', exc)
                self._discovery_status(f'UDP discovery on port {wire.DISCOVERY_PORT}: {exc}')
                stop.wait(10)

    def _discovery_status(self, message):
        try:
            with self._db() as db:
                _state(db, 'discovery_error', message[:500])
            return True
        except sqlite3.Error as exc:
            logging.getLogger(__name__).warning('Could not save discovery status: %s', exc)
            return False

    def _sighting(self, identity, endpoint):
        with self._db() as db:
            db.execute('DELETE FROM sightings WHERE seen<?', (_now() - 30,))
            db.execute('DELETE FROM sightings WHERE id IN (SELECT id FROM sightings ORDER BY seen DESC LIMIT -1 OFFSET 128)')
            db.execute('INSERT OR REPLACE INTO sightings VALUES (?,?,?)', (identity, endpoint, _now()))

    def peers(self):
        with self._db() as db:
            return [dict(r) for r in db.execute(
                'SELECT id AS peer_id,name,address,seen AS last_seen FROM peers ORDER BY name,id')]

    def status(self):
        with self._db() as db:
            return dict(running=self._started, owner=self._owner is not None,
                        addresses=json.loads(_state(db, 'addresses') or '[]'),
                        address=_state(db, 'address'), port=int(_state(db, 'port') or 0),
                        name=_state(db, 'name'), peer_id=self._identity or _state(db, 'identity'),
                        peers=self.peers(),
                        last_sync=int(_state(db, 'last_sync') or 0),
                        error=_state(db, 'error'),
                        peer_errors=json.loads(_state(db, 'peer_errors') or '{}'),
                        discovery_error=_state(db, 'discovery_error'))

    def forget(self, peer_id):
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('DELETE FROM peers WHERE id=?', (peer_id,))
            db.execute('DELETE FROM sightings WHERE id=?', (peer_id,))
            for key in ('pending', 'receipt'):
                saved = _near_get(db, key)
                if saved and saved.get('peer_id') == peer_id:
                    _near_set(db, key, None)
            _near_set(db, 'completed', [p for p in _near_get(db, 'completed', []) if p != peer_id])
            for key in ('candidates', 'probed'):
                saved = _near_get(db, key, {})
                saved.pop(peer_id, None)
                _near_set(db, key, saved)
            errors = json.loads(_state(db, 'peer_errors') or '{}')
            errors.pop(peer_id, None)
            _state(db, 'peer_errors', json.dumps(errors))
            _state(db, 'error', '\n'.join(errors.values())[:500])

    def _peer_snapshot(self):
        # Tokens stay private; they let an older network attempt distinguish a
        # forgotten/re-paired device from the same identity's new authorization.
        with self._db() as db:
            return [dict(r) for r in db.execute('SELECT id AS peer_id,name,token FROM peers ORDER BY name,id')]

    def _save_peer_errors(self, failures, checked=False):
        with self._db() as db:
            db.execute('BEGIN IMMEDIATE')
            current = dict(db.execute('SELECT id,token FROM peers'))
            errors = {}
            for peer, message in failures:
                if current.get(peer['peer_id']) == peer['token']:
                    previous = errors.get(peer['peer_id'])
                    errors[peer['peer_id']] = previous + '; ' + message if previous else message
            _state(db, 'peer_errors', json.dumps(errors))
            _state(db, 'error', '\n'.join(errors.values())[:500])
            if checked:
                _state(db, 'last_sync', _now())
            return list(errors.values())

    def _device(self):
        if not self._started:
            self.start()
        # A companion process can hold the lock just before publishing its first address.
        for _ in range(30):
            with self._db() as db:
                port = int(_state(db, 'port') or 0)
                if port:
                    return dict(id=self._identity, name=_state(db, 'name'), port=port)
            if self._stopped.wait(0.1):
                break
        raise RuntimeError('The local peer listener has not started.')

    def remote(self, peer_id, op, payload=None):
        """Send a JSON object to a paired device over its pinned TLS channel."""
        if op not in _OPERATIONS:
            raise ValueError('Unsupported sharing operation.')
        if payload is None:
            payload = {}
        if not isinstance(payload, dict):
            raise ValueError('Expected a sharing request object.')
        if not self._started:
            raise RuntimeError('Open device sharing first.')
        with self._db() as db:
            row = db.execute('SELECT token,address FROM peers WHERE id=?', (peer_id,)).fetchone()
            if not row:
                raise ValueError('Pair this device first.')
            port = int(_state(db, 'port') or 0)
            observed = db.execute('SELECT address FROM sightings WHERE id=? AND seen>?',
                                  (peer_id, _now()-30)).fetchone()
        header = dict(op=op, token=row['token'], id=self._identity, port=port,
                      protocol=1)
        targets = list(dict.fromkeys([row['address']] + ([observed[0]] if observed else [])))
        for index, endpoint in enumerate(targets):
            with self._db() as db:
                if not db.execute('SELECT 1 FROM peers WHERE id=? AND token=?',
                                  (peer_id, row['token'])).fetchone():
                    raise ValueError('Device was forgotten while this request was in progress.')
            try:
                _, result = wire.call(endpoint, peer_id, header, payload)
            except (OSError, ValueError):
                if index == len(targets)-1:
                    raise
                continue
            with self._db() as db:
                saved = db.execute('UPDATE peers SET address=?,seen=? WHERE id=? AND token=?',
                                   (endpoint, _now(), peer_id, row['token']))
                if not saved.rowcount:
                    raise ValueError('Device was forgotten while this request was in progress.')
            return result


    def _handle(self, header, stream, host):
        op = header.get('op')
        if isinstance(op, str) and op.startswith('nearby_'):
            return self._nearby_handle(header, stream, host)
        if op not in _OPERATIONS or type(header.get('protocol')) is not int or header['protocol'] != 1:
            raise wire.Refused('Update Meat Pilot on both devices to synchronize.')
        if self.handler is None:
            raise wire.Refused('This device is not sharing a workbook.')
        peer_id, token = header.get('id'), header.get('token')
        if not wire.is_id(peer_id) or not wire.is_id(token):
            raise PermissionError()
        with self._db() as db:
            row = db.execute('SELECT token FROM peers WHERE id=?', (peer_id,)).fetchone()
            if not row or not hmac.compare_digest(row[0], token):
                raise PermissionError()
            port = header.get('port')
            db.execute('UPDATE peers SET seen=? WHERE id=?', (_now(), peer_id))
            if type(port) is int and 0 < port < 65536:
                # An inbound source can be NATed. Retain the known-working address
                # until an outbound TLS connection succeeds at the new endpoint.
                db.execute('INSERT OR REPLACE INTO sightings VALUES (?,?,?)',
                           (peer_id, wire.address(host, port), _now()))
        wire.write(stream, {'ready': True, 'protocol': 1}, wire.HEADER)
        payload = wire.read(stream)
        if not isinstance(payload, dict):
            raise wire.Refused('Invalid sharing request.')
        # Recheck after receiving a slow upload: a user can revoke this peer in the meantime.
        with self._db() as db:
            row = db.execute('SELECT token FROM peers WHERE id=?', (peer_id,)).fetchone()
            if not row or not hmac.compare_digest(row[0], token):
                raise PermissionError()
        result = self.handler(peer_id, op, payload)
        if op in ('snapshot', 'exchange'):
            with self._db() as db:
                _state(db, 'last_sync', _now())
        return {'protocol': 1, 'result': result}

    def wake(self):
        """Schedule an early background exchange after a local change."""
        self._wake.set()

    def sync_once(self):
        self._device()
        return self._sync_active(self._stopped)

    def _sync_active(self, stop):
        with self._sync_lock:
            errors = []
            successes = 0
            if self.sync_peer is not None:
                for peer in self._peer_snapshot():
                    if stop.is_set():
                        break
                    try:
                        self.sync_peer(peer['peer_id'])
                    except (ValueError, OSError, RuntimeError, KeyError, TypeError, sqlite3.Error) as exc:
                        errors.append((peer, wire.error_message(exc, peer['name'])))
                    else:
                        successes += 1
            if stop.is_set():
                return {'checked': successes, 'errors': []}
            messages = self._save_peer_errors(errors, checked=bool(successes))
            return {'checked': successes, 'errors': messages}
