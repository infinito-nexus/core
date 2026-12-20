from __future__ import annotations

import json
import ssl
import sys
import tempfile
import threading
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import Encoding, PrivateFormat

from tests.utils.openbao_stub import make_ca, make_leaf

from . import PROJECT_ROOT

sys.path.insert(0, str(PROJECT_ROOT / "roles/web-app-keycloak/files/python"))
sys.path.insert(0, str(PROJECT_ROOT / "roles/web-app-keycloak/files/python/workspace"))

import workspaces as m


class _Keycloak(BaseHTTPRequestHandler):
    def log_message(self, *args: object) -> None:
        return

    def _answer(self, body: object) -> None:
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers.get("Content-Length") or 0))
        self._answer({"access_token": "t", "expires_in": 300})

    def do_GET(self) -> None:
        self._answer([])


class TestTheServiceAccountTrustsTheDeploymentCa(unittest.TestCase):
    def setUp(self) -> None:
        scratch = Path(self.enterContext(tempfile.TemporaryDirectory()))
        ca_key, ca_cert = make_ca("keycloak test CA")
        leaf_key, leaf_cert = make_leaf(ca_key, ca_cert, "127.0.0.1")
        (scratch / "ca.pem").write_bytes(ca_cert.public_bytes(Encoding.PEM))
        (scratch / "leaf.pem").write_bytes(leaf_cert.public_bytes(Encoding.PEM))
        (scratch / "leaf.key").write_bytes(
            leaf_key.private_bytes(
                Encoding.PEM, PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
        (scratch / "secret").write_text("s3cr3t", encoding="utf-8")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(str(scratch / "leaf.pem"), str(scratch / "leaf.key"))
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Keycloak)
        server.socket = context.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.env = {
            "KC_URL": f"https://127.0.0.1:{server.server_address[1]}",
            "KC_REALM": "r",
            "KC_CLIENT_ID": "workspace-members",
            "KC_CLIENT_SECRET_FILE": str(scratch / "secret"),
            "BAO_CACERT": str(scratch / "ca.pem"),
        }

    def test_the_deployment_ca_verifies_keycloak(self) -> None:
        body, _ = m.service_account(self.env).call("GET", "groups")
        self.assertEqual(body, [])

    def test_without_the_deployment_ca_keycloak_fails_verification(self) -> None:
        kc = m.service_account({**self.env, "BAO_CACERT": ""})
        with self.assertRaises(urllib.error.URLError) as caught:
            kc.call("GET", "groups")
        self.assertIsInstance(caught.exception.reason, ssl.SSLCertVerificationError)


if __name__ == "__main__":
    unittest.main()
