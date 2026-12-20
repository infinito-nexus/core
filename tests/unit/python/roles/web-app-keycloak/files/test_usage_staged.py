from __future__ import annotations

import datetime as dt
import importlib
import io
import json
import os
import shutil
import socket
import ssl
import tempfile
import threading
import unittest
import unittest.mock as mock
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout, suppress
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from tests.utils import openbao_stub
from utils.cache.files import read_text
from utils.tls.client import pinned_connection

kc = importlib.import_module(
    "tests.unit.python.roles.web-app-keycloak.files.test_usage"
)
usage = kc.usage


class StagedInputTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.fake = kc.FakeKeycloak(kc.REALM_USERS)
        self.addCleanup(self.fake.stop)

    def refusal(self, change: dict) -> tuple[int, bool, str]:
        """
        Args:
            change: what replaces fields of the request.

        Returns:
            Exit code, whether a count was written, and standard error.
        """
        request = {**kc.request_for(self.fake, self.scratch.name), **change}
        stderr = io.StringIO()
        with (
            mock.patch.object(
                usage, "origin_opener", lambda request: usage.opener(kc.PlainHTTPS())
            ),
            redirect_stdout(io.StringIO()),
            redirect_stderr(stderr),
        ):
            code = usage.main(["usage.py"], io.StringIO(json.dumps(request)))
        written = Path(self.scratch.name, f"{kc.ADDRESS}.json").exists()
        return code, written, stderr.getvalue()

    def test_a_domain_primary_outside_the_workspace_is_refused_with_its_reason(
        self,
    ) -> None:
        for name, domain in (
            ("platform domain", "example.org"),
            ("bare zone", kc.ZONE),
            ("no domain", ""),
        ):
            with self.subTest(name):
                code, written, stderr = self.refusal({"domain": domain})
                self.assertEqual((code, written, self.fake.calls), (1, False, []))
                self.assertIn(
                    f"stages no DOMAIN_PRIMARY under {kc.WORKSPACE_DOMAIN}", stderr
                )

    def test_negative_control_without_the_domain_guard_the_platform_is_counted(
        self,
    ) -> None:
        with mock.patch.object(usage, "require_workspace_domain", lambda request: None):
            code, written, _ = self.refusal({"domain": "example.org"})
        self.assertEqual((code, written), (0, True))
        self.assertNotEqual(self.fake.calls, [])

    def test_a_self_signed_host_without_a_staged_ca_is_refused_with_its_reason(
        self,
    ) -> None:
        code, written, stderr = self.refusal({"self_signed": "True", "ca": ""})
        self.assertEqual((code, written, self.fake.calls), (1, False, []))
        self.assertIn("stages no WORKSPACE_TARGET_CA", stderr)

    def test_negative_control_without_the_ca_guard_the_count_runs_untrusted(
        self,
    ) -> None:
        with mock.patch.object(usage, "require_staged_ca", lambda request: None):
            code, written, _ = self.refusal({"self_signed": "True", "ca": ""})
        self.assertEqual((code, written), (0, True))

    def test_a_named_host_is_refused_as_no_pinned_address(self) -> None:
        code, written, stderr = self.refusal({"host": "target"})
        self.assertEqual((code, written), (1, False))
        self.assertIn("no pinned address", stderr)


def tls_material(name: str) -> tuple[str, ssl.SSLContext]:
    """
    Args:
        name: the DNS name the server certificate holds.

    Returns:
        The PEM of a fresh root CA and a server context whose certificate it
        signed for ``name``.
    """
    ca_key, ca_cert = openbao_stub.make_ca("usage test root")
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.UTC)
    leaf = (
        x509.CertificateBuilder()
        .subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)]))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(name)]), critical=False
        )
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )
    directory = tempfile.mkdtemp()
    chain = Path(directory, "server.pem")
    chain.write_bytes(
        leaf.public_bytes(serialization.Encoding.PEM)
        + key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(chain)
    shutil.rmtree(directory)
    return ca_cert.public_bytes(serialization.Encoding.PEM).decode(), context


class FakeEgressProxy:
    """
    Args:
        pinned: the only address a ``CONNECT`` is let through to, as squid
            lets through a pair of ``WORKSPACE_TARGETS``.
        upstream: the local port every let-through tunnel ends at.
    """

    def __init__(self, pinned: str, upstream: int) -> None:
        self.pinned = pinned
        self.upstream = upstream
        self.connects: list[str] = []
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    @property
    def address(self) -> str:
        return f"127.0.0.1:{self.listener.getsockname()[1]}"

    def stop(self) -> None:
        self.listener.close()

    def serve(self) -> None:
        with suppress(OSError):
            while True:
                client, _ = self.listener.accept()
                threading.Thread(
                    target=self.tunnel, args=(client,), daemon=True
                ).start()

    def tunnel(self, client: socket.socket) -> None:
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = client.recv(1)
            if not chunk:
                client.close()
                return
            head += chunk
        method, target, _ = head.split(b"\r\n", 1)[0].decode().split(" ", 2)
        self.connects.append(f"{method} {target}")
        if method != "CONNECT" or target.rpartition(":")[0] != self.pinned:
            client.sendall(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            client.close()
            return
        server = socket.create_connection(("127.0.0.1", self.upstream))
        client.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
        for source, sink in ((client, server), (server, client)):
            threading.Thread(target=self.pump, args=(source, sink), daemon=True).start()

    @staticmethod
    def pump(source: socket.socket, sink: socket.socket) -> None:
        with suppress(OSError):
            while data := source.recv(65536):
                sink.sendall(data)
        with suppress(OSError):
            sink.shutdown(socket.SHUT_WR)


def tunnel_to_the_name(origin, address, proxy, context, timeout):
    """
    Args:
        origin: see ``pinned_connection``.
        address: the pinned address, which this stand-in ignores.
        proxy: see ``pinned_connection``.
        context: see ``pinned_connection``.
        timeout: see ``pinned_connection``.

    Returns:
        The connection a client gets that asks the proxy for the instance
        name instead of the pinned address.
    """
    name = urllib.parse.urlsplit(origin).hostname
    return pinned_connection(origin, name, proxy, context, timeout)


class PinnedTunnelTests(unittest.TestCase):
    def setUp(self) -> None:
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.ca, server_context = tls_material(kc.INSTANCE)
        self.names: list[str] = []
        server_context.sni_callback = lambda sock, name, context: self.names.append(
            name
        )
        self.fake = kc.FakeKeycloak(kc.REALM_USERS, server_context)
        self.addCleanup(self.fake.stop)
        self.proxy = FakeEgressProxy(kc.ADDRESS, self.fake.port)
        self.addCleanup(self.proxy.stop)
        self.origin = f"https://{kc.INSTANCE}:{self.fake.port}"

    def run_through_proxy(self, change: dict, environment: dict) -> tuple[int, str]:
        """
        Args:
            change: what replaces fields of the self-signed request.
            environment: the whole process environment of the run.

        Returns:
            Exit code and standard error of the count.
        """
        request = {
            **kc.request_for(self.fake, self.scratch.name),
            "url": self.origin,
            "self_signed": True,
            "ca": self.ca,
            **change,
        }
        stderr = io.StringIO()
        with (
            mock.patch.dict(os.environ, environment, clear=True),
            redirect_stdout(io.StringIO()),
            redirect_stderr(stderr),
        ):
            code = usage.main(["usage.py"], io.StringIO(json.dumps(request)))
        return code, stderr.getvalue()

    def proxied(self) -> dict:
        return {"EGRESS_PROXY": self.proxy.address}

    def test_the_count_tunnels_to_the_pinned_address_with_the_instance_name(
        self,
    ) -> None:
        code, stderr = self.run_through_proxy({}, self.proxied())
        self.assertEqual(code, 0, stderr)
        text = read_text(str(Path(self.scratch.name, f"{kc.ADDRESS}.json")))
        self.assertEqual(json.loads(text)["active_users"], kc.ACTIVE_PEOPLE)
        self.assertEqual(
            set(self.proxy.connects), {f"CONNECT {kc.ADDRESS}:{self.fake.port}"}
        )
        self.assertEqual(set(self.names), {kc.INSTANCE})
        self.assertEqual(set(self.fake.hosts), {f"{kc.INSTANCE}:{self.fake.port}"})

    def test_negative_control_a_tunnel_to_the_instance_name_is_refused_with_its_reason(
        self,
    ) -> None:
        with mock.patch.object(usage, "pinned_connection", tunnel_to_the_name):
            code, stderr = self.run_through_proxy({}, self.proxied())
        self.assertEqual(code, 1)
        self.assertIn(f"refused {kc.INSTANCE}:{self.fake.port}", stderr)
        self.assertEqual(self.fake.calls, [])

    def test_negative_control_without_the_staged_ca_the_certificate_is_refused(
        self,
    ) -> None:
        code, stderr = self.run_through_proxy(
            {"self_signed": False, "ca": ""}, self.proxied()
        )
        self.assertEqual(code, 1)
        self.assertIn("CERTIFICATE_VERIFY_FAILED", stderr)
        self.assertNotIn(kc.SECRET, stderr)
        self.assertEqual(self.fake.calls, [])

    def test_a_count_without_an_egress_proxy_is_refused_with_its_reason(self) -> None:
        code, stderr = self.run_through_proxy({}, {})
        self.assertEqual(code, 1)
        self.assertIn("EGRESS_PROXY", stderr)


if __name__ == "__main__":
    unittest.main()
