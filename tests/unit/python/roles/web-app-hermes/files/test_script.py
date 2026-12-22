from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import ssl
import unittest
import urllib.error

from utils.cache.files import PROJECT_ROOT

_SPEC = importlib.util.spec_from_file_location(
    "hermes_snapshot", PROJECT_ROOT / "roles/web-app-hermes/files/python/script.py"
)
SCRIPT = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(SCRIPT)

INSTANCE = "pi"
PROJECT = "home-pi"
API = "https://incus.example:8443"
SERVER_CERTIFICATE = "/certs/server.crt"
ARGV = [
    "--api",
    API,
    "--instance",
    INSTANCE,
    "--project",
    PROJECT,
    "--cert-dir",
    "/certs",
    "--server-certificate",
    SERVER_CERTIFICATE,
]


class FakeIncus:
    def __init__(self, create: int = 202, appears_after: int | None = 1) -> None:
        self.create = create
        self.appears_after = appears_after
        self.calls: list = []

    def __call__(self, method: str, path: str, body: bytes | None) -> int:
        self.calls.append((method, path, json.loads(body) if body else None))
        if method == "POST":
            return self.create
        looks = sum(1 for call in self.calls if call[0] == "GET")
        return (
            200
            if self.appears_after is not None and looks > self.appears_after
            else 404
        )


class TestSnapshot(unittest.TestCase):
    def test_the_name_sorts_by_time_and_carries_the_prefix(self) -> None:
        early = SCRIPT.snapshot_name("web-app-hermes", 0)
        late = SCRIPT.snapshot_name("web-app-hermes", 86400)
        self.assertTrue(early.startswith("web-app-hermes-"))
        self.assertLess(early, late)

    def test_a_snapshot_is_requested_for_the_own_instance_and_awaited(self) -> None:
        incus = FakeIncus()
        self.assertTrue(
            SCRIPT.take_snapshot(incus, INSTANCE, PROJECT, "s1", sleep=lambda _: None)
        )
        method, path, body = incus.calls[0]
        self.assertEqual(
            (
                "POST",
                f"/1.0/instances/{INSTANCE}/snapshots?project={PROJECT}",
                {"name": "s1"},
            ),
            (method, path, body),
        )
        self.assertEqual(
            f"/1.0/instances/{INSTANCE}/snapshots/s1?project={PROJECT}",
            incus.calls[-1][1],
        )

    def test_a_refused_request_reports_failure(self) -> None:
        incus = FakeIncus(create=403)
        self.assertFalse(
            SCRIPT.take_snapshot(incus, INSTANCE, PROJECT, "s1", sleep=lambda _: None)
        )
        self.assertEqual(1, len(incus.calls))

    def test_a_snapshot_that_never_appears_reports_failure(self) -> None:
        incus = FakeIncus(appears_after=None)
        self.assertFalse(
            SCRIPT.take_snapshot(
                incus, INSTANCE, PROJECT, "s1", tries=3, sleep=lambda _: None
            )
        )

    def test_main_exits_non_zero_when_no_snapshot_was_taken(self) -> None:
        for incus, code in (
            (FakeIncus(appears_after=0), 0),
            (FakeIncus(create=403), 1),
        ):
            with self.subTest(code=code):
                seen: list = []

                def transport(
                    api: str,
                    cert_dir: str,
                    server: str,
                    incus: FakeIncus = incus,
                    seen: list = seen,
                ) -> FakeIncus:
                    seen.append((api, cert_dir, server))
                    return incus

                with (
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    self.assertEqual(
                        code, SCRIPT.main(ARGV, transport=transport, now=lambda: 0)
                    )
                self.assertEqual([(API, "/certs", SERVER_CERTIFICATE)], seen)

    def test_a_connection_or_tls_failure_raises_the_alert(self) -> None:
        for error in (
            urllib.error.URLError("connection refused"),
            ssl.SSLError("certificate verify failed"),
        ):
            with self.subTest(error=type(error).__name__):

                def transport(
                    api: str, cert_dir: str, server: str, error: OSError = error
                ) -> object:
                    def send(method: str, path: str, body: bytes | None) -> int:
                        raise error

                    return send

                stderr = io.StringIO()
                with (
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(stderr),
                ):
                    code = SCRIPT.main(ARGV, transport=transport, now=lambda: 0)
                self.assertEqual(1, code)
                self.assertTrue(stderr.getvalue().startswith("ALERT: "))

    def test_the_transport_refuses_to_run_without_a_pinned_server_certificate(
        self,
    ) -> None:
        with self.assertRaises(ValueError):
            SCRIPT.https_transport(API, "/certs", "")

    def test_main_alerts_instead_of_snapshotting_without_a_server_certificate(
        self,
    ) -> None:
        argv = [*ARGV[:-1], ""]
        stderr = io.StringIO()
        with (
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(stderr),
        ):
            code = SCRIPT.main(argv, now=lambda: 0)
        self.assertEqual(1, code)
        self.assertTrue(stderr.getvalue().startswith("ALERT: "))


if __name__ == "__main__":
    unittest.main()
