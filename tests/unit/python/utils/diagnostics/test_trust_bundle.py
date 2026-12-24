# covers: tests/utils/openbao_stub.py utils/diagnostics/trust_bundle.py
from __future__ import annotations

import contextlib
import io
import os
import ssl
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from cryptography.hazmat.primitives import serialization

from tests.utils.openbao_stub import make_ca
from utils.diagnostics import trust_bundle


class TrustBundleTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.pem = make_ca("probe")[1].public_bytes(serialization.Encoding.PEM)

    def _bundle(self, name: str, content: bytes) -> Path:
        bundle = self.folder / name
        bundle.write_bytes(content)
        return bundle

    def _report(self, started_with: bytes, configured: dict[str, str]) -> str:
        environ = self._bundle("environ", started_with)
        shown = io.StringIO()
        with (
            mock.patch.dict(os.environ, configured, clear=True),
            contextlib.redirect_stdout(shown),
        ):
            trust_bundle.main(["-", str(environ)])
        return shown.getvalue()

    def test_a_whole_list_is_counted_and_loaded(self):
        bundle = self._bundle("whole.crt", self.pem * 2)
        shown = self._report(b"", {"SSL_CERT_FILE": str(bundle)})
        self.assertIn("certificates begun 2 ended 2", shown)
        self.assertIn("loaded", shown)

    def test_a_cut_off_list_names_the_error(self):
        half = self.pem[: len(self.pem) // 2]
        bundle = self._bundle("torn.crt", half)
        with self.assertRaises(ssl.SSLError):
            self._report(b"", {"SSL_CERT_FILE": str(bundle)})

    def test_the_list_of_the_running_process_wins_and_nothing_else_of_it_shows(self):
        bundle = self._bundle("combined.crt", self.pem)
        started_with = b"SECRET_KEY=hidden\0SSL_CERT_FILE=%s\0" % bytes(bundle)
        shown = self._report(started_with, {"SSL_CERT_FILE": "/configured.crt"})
        self.assertIn(f"path {bundle}", shown)
        self.assertNotIn("hidden", shown)

    def test_a_container_without_a_list_reports_nothing(self):
        self.assertEqual(self._report(b"", {}), "")
