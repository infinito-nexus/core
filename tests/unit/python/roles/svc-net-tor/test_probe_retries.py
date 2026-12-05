from __future__ import annotations

import unittest

from utils.cache.files import read_text

from . import PROJECT_ROOT
from ._probe import FIXTURES, run_probe

TEST_SH = PROJECT_ROOT / "roles" / "svc-net-tor" / "files" / "test" / "test.sh"
SITE = "blog.example.onion"
EXIT_CHECKED = '"${rc}" -eq 0 && '
REDIRECT_THEN_TIMEOUT = FIXTURES / "probe" / "curl" / "redirect_then_timeout.sh"
STALL_THEN_ANSWER = FIXTURES / "probe" / "curl" / "stall_then_answer.sh"


def _calls(stderr: str) -> list[str]:
    return [line for line in stderr.splitlines() if line.startswith("call ")]


class TestTheProbeRetries(unittest.TestCase):
    def test_a_status_with_a_failed_curl_is_no_answer(self) -> None:
        result = run_probe(
            read_text(str(TEST_SH)), (SITE,), REDIRECT_THEN_TIMEOUT, 2, {}
        )

        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(f"[FAIL] {SITE}", result.stdout)
        self.assertEqual(len(_calls(result.stderr)), 2)

    def test_negative_control_a_probe_ignoring_curl_passes_the_timeout(self) -> None:
        script = read_text(str(TEST_SH))
        self.assertIn(EXIT_CHECKED, script)

        result = run_probe(
            script.replace(EXIT_CHECKED, "", 1), (SITE,), REDIRECT_THEN_TIMEOUT, 2, {}
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_only_a_retry_asks_tor_for_a_fresh_circuit(self) -> None:
        result = run_probe(read_text(str(TEST_SH)), (SITE,), STALL_THEN_ANSWER, 3, {})

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        first, second = _calls(result.stderr)
        self.assertNotIn("--proxy-user", first)
        self.assertIn("--proxy-user probe-2:x", second)


if __name__ == "__main__":
    unittest.main()
