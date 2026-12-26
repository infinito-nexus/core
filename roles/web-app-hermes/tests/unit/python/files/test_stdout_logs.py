# covers: roles/web-app-hermes/files/python/access_log.py roles/web-app-hermes/tests/e2e/cli/stdout_logs.py utils/**
from __future__ import annotations

import importlib.util
import logging
import unittest

from utils.cache.files import PROJECT_ROOT

from .test_access_log import access_log, request_fields

MODULE_PATH = PROJECT_ROOT / "roles/web-app-hermes/tests/e2e/cli/stdout_logs.py"

spec = importlib.util.spec_from_file_location("hermes_stdout_logs", MODULE_PATH)
stdout_logs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stdout_logs)

CANARY = "canary-0123456789abcdef"


def plugin_line() -> str:
    """Return what the plugin prints for the refused request of the probe."""
    fields = request_fields("/v1/models?x=PLANTED1", "http://example.org/?x=PLANTED2")
    fields["response_status"] = 401
    fields["request_header"]["User-Agent"] = CANARY
    record = logging.makeLogRecord(fields)
    return access_log.AccessFormatter().format(record) + "\n"


ACCESS = plugin_line()
REFUSED = (
    "2026-12-24 05:32:28,154 WARNING gateway.platforms.api_server: API server "
    "rejected invalid API key: remote='172.18.0.1' peer_ip='172.18.0.1' "
    f"method='GET' path='/v1/models' user_agent='{CANARY}'\n"
)


def verdict(log: str) -> str:
    return stdout_logs.verdict(log, CANARY, ["PLANTED1", "PLANTED2", "PLANTED3"])


class TestVerdict(unittest.TestCase):
    def test_the_lines_of_the_real_container_pass(self) -> None:
        self.assertEqual("", verdict(REFUSED + ACCESS))

    def test_a_missing_access_line_fails(self) -> None:
        self.assertIn("0 access lines", verdict(REFUSED))

    def test_an_access_line_written_twice_fails(self) -> None:
        self.assertIn("2 access lines", verdict(REFUSED + ACCESS + ACCESS))

    def test_the_access_line_of_the_image_fails(self) -> None:
        raw = ACCESS.replace("/v1/models", "/v1/models?x=PLANTED1")
        self.assertIn("0 access lines", verdict(REFUSED + raw))

    def test_a_missing_refusal_fails(self) -> None:
        self.assertIn("rejected invalid API key", verdict(ACCESS))

    def test_a_planted_word_anywhere_fails(self) -> None:
        self.assertIn(
            "holds the query string", verdict(REFUSED + ACCESS + "error: PLANTED2\n")
        )


if __name__ == "__main__":
    unittest.main()
