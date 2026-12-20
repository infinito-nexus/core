from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.meta.roles.applications.resolution.priority.__main__ import (
    PRIORITY_CAP,
    priority_roles,
    seed_roles,
)
from utils.roles.mapping import ROLE_FILE_VARS_MAIN


def _mk_role(roles_dir: Path, name: str, *, application_id: str | None) -> None:
    vars_file = roles_dir / name / ROLE_FILE_VARS_MAIN
    vars_file.parent.mkdir(parents=True, exist_ok=True)
    body = f"application_id: {application_id}\n" if application_id else "other: 1\n"
    vars_file.write_text(body, encoding="utf-8")


class TestPriorityRoles(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles_dir = Path(tmp.name) / "roles"

    def test_changed_and_new_roles_are_merged_sorted(self) -> None:
        _mk_role(self.roles_dir, "web-app-b", application_id="web-app-b")
        _mk_role(self.roles_dir, "web-app-a", application_id="web-app-a")
        result = priority_roles(
            ["roles/web-app-b/tasks/main.yml"], ["web-app-a"], self.roles_dir
        )
        self.assertEqual(result, ["web-app-a", "web-app-b"])

    def test_tests_path_seeds_role_and_non_role_paths_are_ignored(self) -> None:
        _mk_role(self.roles_dir, "web-app-x", application_id="web-app-x")
        paths = [
            "tests/integration/roles/web-app-x/test_x.py",
            "docs/readme.md",
            "Makefile",
            "roles/README.md",
            "tests/unit/test_top.py",
        ]
        self.assertEqual(seed_roles(paths, self.roles_dir), {"web-app-x"})
        self.assertEqual(priority_roles(paths, [], self.roles_dir), ["web-app-x"])

    def test_role_without_directory_or_application_id_is_dropped(self) -> None:
        _mk_role(self.roles_dir, "svc-lib", application_id=None)
        paths = ["roles/svc-lib/tasks/main.yml", "roles/gone/tasks/main.yml"]
        self.assertEqual(priority_roles(paths, [], self.roles_dir), [])

    def test_union_above_cap_falls_back_to_new_roles_only(self) -> None:
        names = [f"web-app-r{i:02d}" for i in range(PRIORITY_CAP)]
        for name in names:
            _mk_role(self.roles_dir, name, application_id=name)
        _mk_role(self.roles_dir, "web-app-new", application_id="web-app-new")
        paths = [f"roles/{name}/tasks/main.yml" for name in names]
        self.assertEqual(
            priority_roles(paths, ["web-app-new"], self.roles_dir), ["web-app-new"]
        )

    def test_union_at_cap_keeps_everything(self) -> None:
        names = [f"web-app-r{i:02d}" for i in range(PRIORITY_CAP - 1)]
        for name in names:
            _mk_role(self.roles_dir, name, application_id=name)
        _mk_role(self.roles_dir, "web-app-new", application_id="web-app-new")
        paths = [f"roles/{name}/tasks/main.yml" for name in names]
        result = priority_roles(paths, ["web-app-new"], self.roles_dir)
        self.assertEqual(len(result), PRIORITY_CAP)


if __name__ == "__main__":
    unittest.main()
