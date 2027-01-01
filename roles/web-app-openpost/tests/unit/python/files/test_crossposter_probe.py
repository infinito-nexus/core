# covers: roles/web-app-openpost/tests/e2e/cli/openpost/**
from __future__ import annotations

import base64
import importlib
import io
import json
import os
import sys
import tempfile
import unittest
import unittest.mock as mock
from contextlib import redirect_stdout
from pathlib import Path

from utils import PROJECT_ROOT

sys.path.insert(
    0, str(PROJECT_ROOT / "roles" / "web-app-openpost" / "tests" / "e2e" / "cli")
)

POLL_SECONDS = 60
ROUTE = {"name": "ci-review", "platform": "mastodon", "mode": "review"}


def _encoded(value: object) -> str:
    return base64.b64encode(json.dumps(value).encode()).decode()


ENV = {
    "OPENPOST_API_HEADERS_B64": _encoded({}),
    "OPENPOST_ADMIN_EMAIL": "administrator@publish.example",
    "OPENPOST_ADMIN_PASSWORD_B64": "",
    "OPENPOST_RELAY_TARGETS": "{}",
    "OPENPOST_DEADLINE_SECONDS": "3600",
    "OPENPOST_PUBLIC_URL": "https://publish.example",
    "OPENPOST_TOR_SUFFIX": "",
    "OPENPOST_INTERNAL_URL": "http://openpost:8080",
    "OPENPOST_SSO_ENABLED": "false",
    "OPENPOST_CONTAINER": "openpost",
    "OPENPOST_SIMULATOR_PLATFORMS": "[]",
    "OPENPOST_UNCONFIGURED_PLATFORMS": "[]",
    "OPENPOST_S3_PUBLIC_URL": "",
    "OPENPOST_SIMULATOR_HOST": "simulator.example",
    "OPENPOST_PROVIDER_URL": "",
    "OPENPOST_DB_CONTAINER": "postgres",
    "OPENPOST_DB_NAME": "openpost",
    "OPENPOST_DB_USER": "openpost",
    "OPENPOST_DB_PASSWORD_B64": "",
    "OPENPOST_MAIL_RECIPIENT": "",
    "OPENPOST_SMTP_ENABLED": "false",
    "OPENPOST_SSO_ADMIN_EMAIL": "",
    "OPENPOST_PEERTUBE_USERNAME": "",
    "OPENPOST_PEERTUBE_PASSWORD_B64": "",
    "OPENPOST_MEMBER_MAILBOX": "",
    "OPENPOST_PROXY_ADDRESS": "",
    "OPENPOST_CROSSPOSTER_ROUTES_B64": _encoded([ROUTE]),
    "OPENPOST_CROSSPOSTER_SECRETS_FILE": "",
    "OPENPOST_CROSSPOSTER_CONTAINER": "crossposter",
    "OPENPOST_CROSSPOSTER_CONFIG": "/config/crossposter.json",
    "OPENPOST_CROSSPOSTER_POLL_SECONDS": str(POLL_SECONDS),
    "OPENPOST_CROSSPOSTER_RETRY_SECONDS": "60",
}

with mock.patch.dict(os.environ, ENV):
    api = importlib.import_module("openpost.api")
    probe = importlib.import_module("openpost.crossposter")


class _Stack:
    """Args:
    active_after: seconds until the crossposter stores the route's cursor.
    """

    def __init__(self, active_after: float) -> None:
        self.active_after = active_after
        self.now = 0.0
        self.first_post: float | None = None
        self.output = io.StringIO()
        self.failures: list[str] = []

    def sleep(self, seconds: float) -> None:
        self.now += seconds

    def sql(self, statement: str, *parameters: str) -> list[list[str]]:
        return [[ROUTE["name"]]] if self.now >= self.active_after else []

    def scenarios(self, *arguments: object) -> set[str]:
        self.first_post = self.now
        return set()

    def run(self, container: str) -> _Stack:
        with tempfile.TemporaryDirectory() as folder:
            tokens = Path(folder, "secrets.json")
            tokens.write_text(json.dumps({"routes": {ROUTE["name"]: "token"}}))
            with (
                mock.patch.multiple(
                    probe,
                    SECRETS_FILE=str(tokens),
                    CROSSPOSTER=container,
                    DEADLINE=3600.0,
                    SCENARIO_RUNNERS={ROUTE["platform"]: self.scenarios},
                    sql=self.sql,
                    fill_sets=mock.DEFAULT,
                    check_instance=mock.DEFAULT,
                    check_listing=mock.DEFAULT,
                ),
                mock.patch.object(probe.time, "sleep", self.sleep),
                mock.patch.object(probe.time, "monotonic", lambda: self.now),
                mock.patch.object(api, "failures", self.failures),
                redirect_stdout(self.output),
            ):
                probe.check_crossposter("token", "workspace")
        return self


class TestActivation(unittest.TestCase):
    def test_the_first_post_waits_until_the_route_is_active(self) -> None:
        late = _Stack(active_after=POLL_SECONDS * 3 + 7).run("crossposter")
        self.assertGreaterEqual(late.first_post, late.active_after)
        self.assertEqual([], late.failures)

    def test_an_active_route_costs_no_wait(self) -> None:
        self.assertEqual(0, _Stack(active_after=0).run("crossposter").first_post)

    def test_a_route_that_never_becomes_active_is_named(self) -> None:
        stack = _Stack(active_after=float("inf")).run("crossposter")
        self.assertEqual(
            ["every route is active before the first post"], stack.failures
        )
        self.assertIn(ROUTE["name"], stack.output.getvalue())

    def test_a_crossposter_on_another_node_is_given_two_polls(self) -> None:
        self.assertEqual(POLL_SECONDS * 2, _Stack(active_after=0).run("").first_post)


if __name__ == "__main__":
    unittest.main()
