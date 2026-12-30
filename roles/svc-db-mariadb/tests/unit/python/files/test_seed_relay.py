from __future__ import annotations

import importlib.util
import io
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-db-mariadb/files/python/seed_relay.py"
_spec = importlib.util.spec_from_file_location("seed_relay", SCRIPT)
relay = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(relay)

SECRET = b"shared"


class TestHandshake(unittest.TestCase):
    def _accepts(self, secret: bytes, label: bytes) -> bool:
        """
        Args:
            secret: the secret the connecting peer answers with.
            label: the side the connecting peer claims to be.

        Returns:
            Whether the accepting side lets the peer in.
        """
        with socket.create_server(("127.0.0.1", 0)) as server:

            def connect() -> None:
                with socket.create_connection(server.getsockname()) as peer:
                    nonce = relay.read_exact(peer, relay.NONCE_BYTES)
                    peer.sendall(relay.answer(secret, label, "127.0.0.1", nonce))

            client = threading.Thread(target=connect)
            client.start()
            self.addCleanup(client.join)
            conn, _ = server.accept()
            with conn:
                return relay.authenticated(conn, SECRET)

    def test_only_a_sender_that_holds_the_secret_is_let_in(self) -> None:
        self.assertTrue(self._accepts(SECRET, relay.SENDER_LABEL))
        self.assertFalse(self._accepts(b"other", relay.SENDER_LABEL))
        self.assertFalse(self._accepts(SECRET, relay.RECEIVER_LABEL))


class TestStream(unittest.TestCase):
    def test_a_backup_longer_than_one_chunk_arrives_whole(self) -> None:
        backup = b"x" * (relay.CHUNK + 7)
        sink = io.BytesIO()
        self.assertEqual(relay.pump(io.BytesIO(backup), sink), len(backup))
        self.assertEqual(sink.getvalue(), backup)

    def test_an_empty_secret_is_refused(self) -> None:
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "secret"
        path.write_bytes(b" \n")
        with self.assertRaises(ValueError):
            relay.read_secret(str(path))


if __name__ == "__main__":
    unittest.main()
