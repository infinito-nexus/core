from __future__ import annotations

import unittest

from ._spec_secrets_wiring import role_vars
from .test_spec_secrets_helper import load_helper, run_helper

RUNNER_TAIL = ("npx", "--no-install", "playwright", "test")
BYPASS_ARGUMENTS = (
    ("--{reporter=html,trace=on}",),
    ("$OPTS",),
    ("`opts`",),
    ("$(opts)",),
    ("$'--reporter=html'",),
)
ARGUMENTS = (
    ((), 0),
    (("--grep", "talk admin"), 0),
    (("--grep=design:", "--grep-invert", "gallery"), 0),
    (("--retries=2", "--workers=4", "--project=chromium", "playwright.spec.js:12"), 0),
    (("--reporter=html",), 1),
    (("--output=/reports/x",), 1),
    (("--trace=on",), 1),
    (("-c", "x.config.js"), 1),
    (("--config=x.config.js",), 1),
    (("--ui",), 1),
    (("--grep", "$HOME"), 1),
    (("-u",), 1),
    (("--grep",), 1),
    (("--grep", "-u"), 1),
    (("tests/../x.spec.js",), 1),
    *((words, 1) for words in BYPASS_ARGUMENTS),
)
DENYLIST = (
    "elif not SPEC.fullmatch(word):",
    'elif name in ("--reporter", "--output", "--trace", "-c", "--config", "-u"):',
)


class TestSpecSecretsAllowlist(unittest.TestCase):
    def test_only_allowed_arguments_pass(self) -> None:
        module = load_helper()
        for words, code in ARGUMENTS:
            with self.subTest(words=words):
                self.assertEqual(run_helper(module, "arguments", *words)[0], code)

    def test_the_command_is_a_constant_that_takes_checked_arguments_only(self) -> None:
        module = load_helper()
        self.assertEqual(tuple(module.RUNNER[-4:]), RUNNER_TAIL)
        self.assertEqual(
            module.playwright(["--grep", "x"]), [*module.RUNNER, "--grep", "x"]
        )
        for words, code in ARGUMENTS:
            if code:
                with (
                    self.subTest(words=words),
                    self.assertRaises(module.SpecSecretsError),
                ):
                    module.playwright(list(words))

    def test_the_default_arguments_pass_and_no_variable_holds_the_runner(self) -> None:
        variables = role_vars()
        defaults = variables["TEST_E2E_PLAYWRIGHT_ARGUMENTS"]
        self.assertIsInstance(defaults, list)
        self.assertEqual(run_helper(load_helper(), "arguments", *defaults)[0], 0)
        self.assertNotIn("TEST_E2E_PLAYWRIGHT_RUNNER", variables)


class TestSpecSecretsAllowlistNegativeControls(unittest.TestCase):
    def test_a_denylist_check_is_caught_letting_a_shell_form_through(self) -> None:
        denying = load_helper(DENYLIST)
        for words in BYPASS_ARGUMENTS:
            with self.subTest(words=words):
                self.assertEqual(run_helper(denying, "arguments", *words)[0], 0)


if __name__ == "__main__":
    unittest.main()
