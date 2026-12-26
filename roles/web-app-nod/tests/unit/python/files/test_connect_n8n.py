# covers: roles/web-app-nod/files/python/connect_n8n.py roles/web-app-nod/tests/unit/*/**
"""Which connection counts, and which failure is worth another try."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import unittest
import unittest.mock as mock

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-nod/files/python/connect_n8n.py"
INSTANCE = "http://n8n:5678"
OWN_CLOUD = "https://someone.example.test"
SLUG = "n8n"
CONNECTED = "connected"
TRY_AGAIN = 75
GIVE_UP = 1


def _module():
    spec = importlib.util.spec_from_file_location("connect_n8n", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def app(slug: str, status: str, origin: str) -> dict:
    """One entry of Nod's list of apps.

    Args:
        slug: the app.
        status: what Nod says about the connection.
        origin: origin the connection leads to.
    """
    path = {"id": "1", "kind": "mcp", "endpoint": f"{origin}/mcp-server/http"}
    return {"slug": slug, "status": status, "accessPaths": [path]}


class TestConnected(unittest.TestCase):
    def connected(self, *apps: dict) -> bool:
        module = _module()
        with mock.patch.object(module, "call", return_value=(200, list(apps), [])):
            return module.connected("http://nod", {}, INSTANCE)

    def test_the_n8n_of_the_platform_counts(self) -> None:
        others = app(SLUG, CONNECTED, OWN_CLOUD)
        self.assertTrue(self.connected(others, app(SLUG, CONNECTED, INSTANCE)))

    def test_nothing_else_counts(self) -> None:
        for other in (
            app(SLUG, CONNECTED, OWN_CLOUD),
            app(SLUG, CONNECTED, f"{INSTANCE}0"),
            app(SLUG, "disconnected", INSTANCE),
            app("notion", CONNECTED, INSTANCE),
        ):
            with self.subTest(app=other):
                self.assertFalse(self.connected(other))


class TestExpect(unittest.TestCase):
    def exit_status(self, status: int) -> int:
        with (
            contextlib.redirect_stderr(io.StringIO()),
            self.assertRaises(SystemExit) as stop,
        ):
            _module().expect("a step", status)
        return stop.exception.code

    def test_a_refusal_ends_the_deploy_at_once(self) -> None:
        for status in (400, 401, 403, 404, 500):
            with self.subTest(status=status):
                self.assertEqual(self.exit_status(status), GIVE_UP)

    def test_a_busy_or_starting_service_gets_another_try(self) -> None:
        for status in (429, 502, 503, 504):
            with self.subTest(status=status):
                self.assertEqual(self.exit_status(status), TRY_AGAIN)


if __name__ == "__main__":
    unittest.main()
