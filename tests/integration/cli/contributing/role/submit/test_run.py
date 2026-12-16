from __future__ import annotations

import unittest

from cli.contributing.role.repository.render import CALLER
from cli.contributing.role.submit.run import CORE_VERIFY, run_errors
from tests.integration.cli.contributing.role.submit._fixtures import green_run
from tests.unit.python.cli.contributing.role.repository._fixtures import (
    COMMIT,
    OTHER_COMMIT,
)

SLUG = "infinito-nexus/i8-role-notesexample"
ROLE_COMMIT = "f" * 40
URL = f"https://github.com/{SLUG}/actions/runs/7"


def _errors(**changes) -> list[str]:
    run = {**green_run(SLUG, ROLE_COMMIT, COMMIT, URL), **changes}
    return run_errors(run, SLUG, ROLE_COMMIT, COMMIT, URL)


class TestRunErrors(unittest.TestCase):
    def test_a_green_run_of_the_caller_at_the_pin_passes(self):
        self.assertEqual([], _errors())

    def test_every_broken_property_is_refused(self):
        forged = [{"path": f"{CORE_VERIFY}@main", "sha": OTHER_COMMIT}]
        cases = {
            "another workflow file": {"path": str(CALLER.parent / "forge")},
            "another repository": {"repository": {"full_name": "someone/fork"}},
            "a fork head": {"head_repository": {"full_name": "someone/fork"}},
            "another commit": {"head_sha": "e" * 40},
            "a red run": {"conclusion": "failure"},
            "a running run": {"status": "in_progress", "conclusion": None},
            "another run url": {"html_url": f"{URL}0"},
            "core verify at another ref": {"referenced_workflows": forged},
            "no core verify": {"referenced_workflows": []},
            "core verify twice": {
                "referenced_workflows": [
                    *green_run(SLUG, ROLE_COMMIT, COMMIT, URL)["referenced_workflows"],
                    *forged,
                ]
            },
        }
        for case, changes in cases.items():
            with self.subTest(case=case):
                self.assertEqual(1, len(_errors(**changes)))


if __name__ == "__main__":
    unittest.main()
