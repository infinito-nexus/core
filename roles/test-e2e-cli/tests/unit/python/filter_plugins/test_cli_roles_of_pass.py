from __future__ import annotations

import runpy
import tempfile
import unittest
from pathlib import Path

from ansible.errors import AnsibleFilterError

from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_META_TESTS

from . import PROJECT_ROOT

PLUGIN = PROJECT_ROOT / "roles/test-e2e-cli/filter_plugins/cli_roles_of_pass.py"


class TestEveryTestRunsInOnePass(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.select = runpy.run_path(str(PLUGIN))["FilterModule"]().filters()[
            "cli_roles_of_pass"
        ]

    def _declare(self, role: str, tests: dict) -> None:
        dump_yaml(self.root / "roles" / role / ROLE_FILE_META_TESTS, tests)

    def test_a_late_test_runs_in_the_late_pass_only(self) -> None:
        self._declare("web-app-guide", {"cli": {"late": True}})
        self._declare("web-app-bar", {"cli": {"timeout": 60}})
        self._declare("web-app-foo", {"skip": ["host"]})
        roles = ["web-app-bar", "web-app-foo", "web-app-guide", "web-app-undeclared"]
        self.assertEqual(
            ["web-app-bar", "web-app-foo", "web-app-undeclared"],
            self.select(roles, str(self.root), late=False, undeclared=False),
        )
        self.assertEqual(
            ["web-app-guide"],
            self.select(roles, str(self.root), late=True, undeclared=False),
        )

    def test_a_role_that_declares_nothing_runs_in_the_pass_it_is_told(self) -> None:
        self._declare("web-app-guide", {"cli": {"late": False}})
        roles = ["web-app-guide", "web-app-undeclared"]
        self.assertEqual(
            ["web-app-undeclared"],
            self.select(roles, str(self.root), late=True, undeclared=True),
        )
        self.assertEqual(
            ["web-app-guide"],
            self.select(roles, str(self.root), late=False, undeclared=True),
        )

    def test_late_takes_no_word_for_an_answer(self) -> None:
        self._declare("web-app-guide", {"cli": {"late": "no"}})
        with self.assertRaisesRegex(AnsibleFilterError, "web-app-guide"):
            self.select(["web-app-guide"], str(self.root), late=False, undeclared=False)


if __name__ == "__main__":
    unittest.main()
