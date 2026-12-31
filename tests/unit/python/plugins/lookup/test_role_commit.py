# covers: ansible.cfg
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from ansible.errors import AnsibleError

from cli.administration.roles.marker import MARKER_FILE, marker_text
from plugins.lookup.role_commit import LookupModule

ROLE = "web-app-cst-demo"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
ORIGIN = (
    f"https://example.invalid/demo.git ansible/roles/{ROLE} @ v0.4.3 (commit {COMMIT})"
)


class TestRoleCommit(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.variables = {"playbook_dir": str(self.root)}

    def _place(self, directory: str, commit: str) -> None:
        role = self.root / "roles" / directory
        role.mkdir(parents=True)
        (role / MARKER_FILE).write_text(
            marker_text(directory, directory, ORIGIN, "0.4.3", commit, ""),
            encoding="utf-8",
        )

    def _lookup(self, application_id: str) -> list[str]:
        return LookupModule().run([application_id], variables=self.variables)

    def test_returns_the_commit_the_pull_resolved(self):
        self._place(ROLE, COMMIT)
        self.assertEqual([COMMIT], self._lookup(ROLE))

    def test_a_local_pull_without_a_commit_fails_naming_the_pin(self):
        self._place(ROLE, "")
        with self.assertRaisesRegex(AnsibleError, "recorded no commit.*source.version"):
            self._lookup(ROLE)

    def test_an_abbreviated_commit_is_refused(self):
        self._place(ROLE, COMMIT[:12])
        with self.assertRaisesRegex(AnsibleError, "recorded no commit"):
            self._lookup(ROLE)

    def test_a_role_the_pull_did_not_place_fails(self):
        (self.root / "roles" / ROLE).mkdir(parents=True)
        with self.assertRaisesRegex(AnsibleError, "was not placed by a pull"):
            self._lookup(ROLE)

    def test_a_marker_naming_another_directory_fails(self):
        self._place("web-app-cst-other", COMMIT)
        (self.root / "roles" / "web-app-cst-other").rename(self.root / "roles" / ROLE)
        with self.assertRaisesRegex(AnsibleError, "was not placed by a pull"):
            self._lookup(ROLE)

    def test_a_pulled_role_with_a_normal_name_returns_its_commit(self):
        self._place("web-app-demo", COMMIT)
        self.assertEqual([COMMIT], self._lookup("web-app-demo"))

    def test_an_in_tree_role_is_refused(self):
        (self.root / "roles" / "web-app-nextcloud").mkdir(parents=True)
        with self.assertRaisesRegex(AnsibleError, "was not placed by a pull"):
            self._lookup("web-app-nextcloud")

    def test_exactly_one_term_is_required(self):
        with self.assertRaises(AnsibleError):
            LookupModule().run([], variables=self.variables)

    def test_playbook_dir_is_required(self):
        with self.assertRaisesRegex(AnsibleError, "playbook_dir"):
            LookupModule().run([ROLE], variables={})


if __name__ == "__main__":
    unittest.main()
