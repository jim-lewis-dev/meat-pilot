"""Android generates its TLS identity with JCA and stores it in app-private storage."""
from java import jclass

import peer_service


def start(directory, device_name):
    host = jclass("dev.jimlewis.meatpilot.PeerHost")
    return peer_service.open_service(
        directory, device_name,
        cert_factory=lambda cert, key: host.createIdentity(str(cert), str(key)))
