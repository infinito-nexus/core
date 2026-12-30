from __future__ import annotations

import re
import unittest

from utils.cache.files import PROJECT_ROOT, read_text

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
SPEC = ROLE / "tests" / "e2e" / "playwright" / "test-workspace-runners.js"
CHECK_SKIP = "SEMAPHORE_EGRESS_CHECK_SKIP"
TEST_ENV = ROLE / "templates" / "test.env.j2"
TEST_SH = ROLE / "tests" / "e2e" / "cli" / "test.sh"
FIXTURE = ROLE / "tests" / "e2e" / "playwright" / "workspace-fixture.js"
PLAYWRIGHT_ENV = ROLE / "templates" / "playwright.env.j2"
SKIP_LINE = 'if [ -n "${SEMAPHORE_TEST_WORKSPACES_SKIP}" ]; then'
REQUIRE = re.compile(r"function requireWorkspaces\([^)]*\) \{\n(.*?)\n\}", re.DOTALL)
OWN_SKIP = (
    "  function requireWorkspaces() {\n"
    '    shared.skipUnlessServiceEnabled("sso");\n'
    "  }\n"
)
R8_SKIP = 'if [ "${SEMAPHORE_TEST_WORKSPACES_ENABLED}" != "true" ]; then'
PLAYWRIGHT_SKIP = (
    "SEMAPHORE_WORKSPACES_SKIP={{ SEMAPHORE_WORKSPACES_SKIP | dotenv_quote }}"
)
MARK_LINE = 'if [ -z "${SEMAPHORE_TEST_JOURNAL_SINCE}" ]; then'


def env_value(key):
    """Args:
    key: a key of ``templates/test.env.j2``.

    Returns:
        Its value as the template writes it.
    """
    return next(
        line.partition("=")[2]
        for line in read_text(str(TEST_ENV)).splitlines()
        if line.startswith(f"{key}=")
    )


def skip_findings(test_sh, fixture, runners):
    """Args:
    test_sh: the text of ``tests/e2e/cli/test.sh``, possibly planted.
    fixture: the text of ``workspace-fixture.js``.
    runners: the text of the workspace runners spec, possibly planted.

    Returns:
        Every skip of the CLI check or of the workspace specs that reads
        another source than ``SEMAPHORE_WORKSPACES_SKIP``, which
        ``SEMAPHORE_EGRESS_CHECK_SKIP`` hands on to the check.
    """
    findings = []
    if env_value("SEMAPHORE_TEST_WORKSPACES_SKIP") != (
        f"{{{{ {CHECK_SKIP} | quote }}}}"
    ):
        findings.append("test.env carries another skip")
    if PLAYWRIGHT_SKIP not in read_text(str(PLAYWRIGHT_ENV)):
        findings.append("playwright.env carries another skip")
    findings += [
        f"test.sh skips on {line}"
        for line in test_sh.splitlines()
        if line.startswith("if [")
        and "SEMAPHORE_TEST_IS_STACK_HOST" not in line
        and line not in (SKIP_LINE, MARK_LINE)
    ]
    body = REQUIRE.search(fixture).group(1)
    if "process.env.SEMAPHORE_WORKSPACES_SKIP" not in body or "shared." in body:
        findings.append("the fixture skips on another source")
    if "function requireWorkspaces" in runners:
        findings.append("the runners spec skips on its own")
    return findings


class TestOneSkipSource(unittest.TestCase):
    def setUp(self):
        self.test_sh = read_text(str(TEST_SH))
        self.fixture = read_text(str(FIXTURE))
        self.runners = read_text(str(SPEC))

    def test_the_cli_check_and_the_specs_skip_on_one_reason(self):  # nocheck: test.text-presence -- cross-file lint: one skip source, mutation-tested  # fmt: skip
        self.assertEqual(skip_findings(self.test_sh, self.fixture, self.runners), [])

    def test_negative_control_an_own_skip_on_either_side_is_caught(self):
        self.assertEqual(self.test_sh.count(SKIP_LINE), 1)
        planted_sh = self.test_sh.replace(SKIP_LINE, R8_SKIP)
        planted_spec = self.runners.replace(
            "exports.register = function (shared) {\n",
            f"exports.register = function (shared) {{\n{OWN_SKIP}",
        )
        self.assertEqual(
            skip_findings(planted_sh, self.fixture, planted_spec),
            [f"test.sh skips on {R8_SKIP}", "the runners spec skips on its own"],
        )


if __name__ == "__main__":
    unittest.main()
