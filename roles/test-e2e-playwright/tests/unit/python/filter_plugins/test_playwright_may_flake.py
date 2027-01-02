from __future__ import annotations

import importlib.util
import re
import unittest
from pathlib import Path

from utils.cache.files import read_text

from . import PROJECT_ROOT

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SUMMARY = "\n  1 failed\n    tests/test-login.js:12:3 › login\n"
VALUE_FAILURE = (
    "    Error: the task must succeed\n\n"
    "    expect(received).toBe(expected) // Object.is equality\n\n"
    "    Expected: {expected}\n"
    '    Received: "error"\n'
)
TRANSIENT = {
    "guest wrapper": "Error: guest: page.goto(http://x.onion/) failed after"
    " Tor-transport retries: page.goto: net::ERR_SOCKS_CONNECTION_FAILED"
    " at http://x.onion/",
    "proxy timed out": "Error: apiRequestContext.fetch: Proxy connection timed out",
    "socks rejected": "Error: apiRequestContext.get: Socks5 proxy rejected connection",
    "socket closed": "Error: apiRequestContext.get: Socket closed",
    "dns": "Error: apiRequestContext.get: getaddrinfo ENOTFOUND x.onion",
    "firefox": "Error: page.goto: NS_ERROR_NET_TIMEOUT",
    "aborted load": "Error: page.goto: NS_BINDING_ABORTED",
    "context destroyed": "Error: page.evaluate: Execution context was destroyed",
    "node fetch": "TypeError: fetch failed",
    "test timeout": "Test timeout of 60000ms exceeded.",
    "worker": "Error: worker process exited unexpectedly (code=null, signal=SIGKILL)",
}
REMOTE_TASK_LINES = (
    "fatal: [platform]: UNREACHABLE!",
    "curl: (7) Failed to connect to x.onion port 443: Connection refused",
    "curl: (6) Could not resolve host: x.onion",
    "Temporary failure in name resolution",
    "502 Bad Gateway",
    "503 Service Unavailable",
    "read: Connection reset by peer",
)
UNREACHABLE = "    fatal: [platform]: UNREACHABLE!\n"


def _failed_with(body: str) -> str:
    return "  1) tests/test-login.js:12:3 › login\n\n" + body + "\n" + SUMMARY


def _fixture(name: str) -> str:
    return read_text(str(FIXTURES / f"{name}.txt"))


def _load_filter():
    plugin_path = (
        PROJECT_ROOT
        / "roles"
        / "test-e2e-playwright"
        / "filter_plugins"
        / "playwright_may_flake.py"
    )
    spec = importlib.util.spec_from_file_location("playwright_may_flake", plugin_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)  # type: ignore[attr-defined]
    return module.FilterModule().filters()["playwright_may_flake"]


class TestPlaywrightMayFlake(unittest.TestCase):
    def setUp(self) -> None:
        self.may_flake = _load_filter()

    def test_real_value_assertions_are_not_retried(self) -> None:
        for name in ("value_assertion", "value_assertion_expects_refusal"):
            with self.subTest(fixture=name):
                self.assertFalse(self.may_flake(_fixture(name)))

    def test_a_real_aligned_expect_timeout_is_retried(self) -> None:
        self.assertTrue(self.may_flake(_fixture("expect_visible_timeout")))

    def test_the_expect_timeout_as_a_value_assertion_is_not_retried(self) -> None:
        output = re.sub(
            r"Error: expect\(locator\)\.toBeVisible\(\) failed",
            "Error: expect(received).toBe(expected) // Object.is equality",
            _fixture("expect_visible_timeout"),
        )
        output = "".join(
            line for line in output.splitlines(keepends=True) if "imeout" not in line
        )
        self.assertFalse(self.may_flake(output))

    def test_a_real_poll_timeout_over_socks_is_retried(self) -> None:
        self.assertTrue(self.may_flake(_fixture("poll_socks_timeout")))

    def test_the_poll_failure_without_its_transport_lines_is_not_retried(
        self,
    ) -> None:
        output = re.sub(
            r"^.*(?:ERR_SOCKS_CONNECTION_FAILED|waiting on the predicate).*\n?",
            "",
            _fixture("poll_socks_timeout"),
            flags=re.MULTILINE,
        )
        self.assertFalse(self.may_flake(output))

    def test_transport_errors_are_retried(self) -> None:
        for case, error in TRANSIENT.items():
            with self.subTest(case=case):
                self.assertTrue(self.may_flake(_failed_with(f"    {error}\n")))

    def test_a_transport_error_a_value_assertion_expects_is_not_retried(
        self,
    ) -> None:
        for case, error in TRANSIENT.items():
            with self.subTest(case=case):
                body = VALUE_FAILURE.format(expected=f'"{error}"')
                self.assertFalse(self.may_flake(_failed_with(body)))

    def test_a_remote_error_status_that_survived_every_attempt_is_not_retried(
        self,
    ) -> None:
        self.assertFalse(self.may_flake(_fixture("remote_status_with_annotations")))

    def test_a_remote_error_status_with_a_transport_line_is_retried(self) -> None:
        output = _fixture("remote_status_with_annotations").replace(
            "    Error: workspace apply task 15 must succeed; its output is in Semaphore\n",
            "    Error: workspace apply task 15 must succeed; its output is in Semaphore\n"
            + UNREACHABLE,
            1,
        )
        self.assertTrue(self.may_flake(output))

    def test_a_transport_line_outside_the_listing_is_not_retried(self) -> None:
        output = _fixture("remote_status_with_annotations")
        output = UNREACHABLE + output.replace("stderr:\n", "stderr:\n" + UNREACHABLE)
        self.assertFalse(self.may_flake(output))

    def test_a_remote_task_transport_line_is_retried(self) -> None:
        for line in REMOTE_TASK_LINES:
            with self.subTest(line=line):
                body = VALUE_FAILURE.replace(
                    "must succeed\n", f"must succeed\n    {line}\n"
                ).format(expected='"success"')
                self.assertTrue(self.may_flake(_failed_with(body)))

    def test_a_remote_task_line_a_value_assertion_expects_is_not_retried(
        self,
    ) -> None:
        for line in REMOTE_TASK_LINES:
            with self.subTest(line=line):
                body = VALUE_FAILURE.format(expected=f'"{line}"')
                self.assertFalse(self.may_flake(_failed_with(body)))

    def test_a_5xx_in_a_received_string_is_retried(self) -> None:
        body = VALUE_FAILURE.replace(
            'Received: "error"', 'Received string: "HTTP/1.1 502 from upstream"'
        ).format(expected='substring: "200"')
        self.assertTrue(self.may_flake(_failed_with(body)))

    def test_a_received_string_without_a_5xx_is_not_retried(self) -> None:
        body = VALUE_FAILURE.replace(
            'Received: "error"', 'Received string: "HTTP/1.1 404 Not Found"'
        ).format(expected='substring: "200"')
        self.assertFalse(self.may_flake(_failed_with(body)))

    def test_a_bare_false_from_an_ok_check_is_retried(self) -> None:
        body = VALUE_FAILURE.replace('Received: "error"', "Received: false")
        self.assertTrue(self.may_flake(_failed_with(body.format(expected="true"))))

    def test_a_bare_true_is_not_retried(self) -> None:
        body = VALUE_FAILURE.replace('Received: "error"', "Received: true")
        self.assertFalse(self.may_flake(_failed_with(body.format(expected="false"))))

    def test_a_5xx_a_value_assertion_received_is_retried(self) -> None:
        body = VALUE_FAILURE.replace('Received: "error"', "Received:   502")
        self.assertTrue(self.may_flake(_failed_with(body.format(expected="< 500"))))

    def test_a_transient_attempt_beside_a_value_assertion_is_retried(self) -> None:
        output = _failed_with(
            VALUE_FAILURE.format(expected='"success"')
            + "\n    Retry #1 ───\n\n    TimeoutError: page.goto: Timeout 30000ms exceeded.\n"
        )
        self.assertTrue(self.may_flake(output))

    def test_a_flaky_test_beside_a_value_failure_is_not_retried(self) -> None:
        output = (
            "  1) tests/test-login.js:12:3 › login\n\n"
            + VALUE_FAILURE.format(expected='"success"')
            + "\n  2) tests/test-apply.js:7:5 › apply\n\n"
            + "    Retry #2 ───\n\n    TimeoutError: page.goto: Timeout 30000ms exceeded.\n\n"
            + SUMMARY
            + "  1 flaky\n    tests/test-apply.js:7:5 › apply\n  3 passed\n"
        )
        self.assertFalse(self.may_flake(output))

    def test_a_transient_failure_listed_as_failed_is_retried(self) -> None:
        output = (
            "  1) tests/test-login.js:12:3 › login\n\n"
            + VALUE_FAILURE.format(expected='"success"')
            + "\n  2) tests/test-apply.js:7:5 › apply\n\n"
            + "    TimeoutError: page.goto: Timeout 30000ms exceeded.\n\n"
            + "\n  2 failed\n    tests/test-login.js:12:3 › login\n"
            + "    tests/test-apply.js:7:5 › apply\n  3 passed\n"
        )
        self.assertTrue(self.may_flake(output))

    def test_an_output_without_numbered_failures_is_retried(self) -> None:
        for output in (None, "", "Error: docker: no such image\n", SUMMARY):
            with self.subTest(output=output):
                self.assertTrue(self.may_flake(output))


if __name__ == "__main__":
    unittest.main()
