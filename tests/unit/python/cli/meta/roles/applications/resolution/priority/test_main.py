# covers: cli/meta/roles/applications/resolution/priority/__main__.py utils/roles/mapping.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.meta.roles.applications.resolution.priority.__main__ import (
    PRIORITY_CAP,
    priority_roles,
    seed_roles,
)
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN, ROLE_FILE_VARS_MAIN


class TestPriorityRoles(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.roles_dir = Path(tmp.name) / "roles"

    def roles(self, *names: str) -> None:
        """
        Args:
            names: role directories to create under ``roles_dir``, each
                declaring ``application_id: <name>``.
        """
        for name in names:
            path = self.roles_dir / name / ROLE_FILE_VARS_MAIN
            path.parent.mkdir(parents=True)
            path.write_text(f"application_id: {name}\n", encoding="utf-8")

    def test_changed_and_new_roles_are_merged_sorted(self) -> None:
        self.roles("web-app-b", "web-app-a")
        result = priority_roles(
            [f"roles/web-app-b/{ROLE_FILE_TASKS_MAIN}"], ["web-app-a"], self.roles_dir
        )
        self.assertEqual(result, ["web-app-a", "web-app-b"])

    def test_tests_path_seeds_role_and_non_role_paths_are_ignored(self) -> None:
        self.roles("web-app-x")
        paths = [
            "roles/web-app-x/tests/integration/python/test_x.py",
            "docs/readme.md",
            "Makefile",
            "roles/README.md",
            "tests/unit/test_top.py",
        ]
        self.assertEqual(seed_roles(paths, self.roles_dir), {"web-app-x"})
        self.assertEqual(priority_roles(paths, [], self.roles_dir), ["web-app-x"])

    def test_role_without_directory_or_application_id_is_dropped(self) -> None:
        library_vars = self.roles_dir / "svc-lib" / ROLE_FILE_VARS_MAIN
        library_vars.parent.mkdir(parents=True)
        library_vars.write_text("other: 1\n", encoding="utf-8")
        paths = [
            f"roles/svc-lib/{ROLE_FILE_TASKS_MAIN}",
            f"roles/gone/{ROLE_FILE_TASKS_MAIN}",
        ]
        self.assertEqual(priority_roles(paths, [], self.roles_dir), [])

    def test_union_above_cap_falls_back_to_new_roles_only(self) -> None:
        names = [f"web-app-r{i:02d}" for i in range(PRIORITY_CAP)]
        self.roles(*names, "web-app-new")
        paths = [f"roles/{name}/{ROLE_FILE_TASKS_MAIN}" for name in names]
        self.assertEqual(
            priority_roles(paths, ["web-app-new"], self.roles_dir), ["web-app-new"]
        )

    def test_union_at_cap_keeps_everything(self) -> None:
        names = [f"web-app-r{i:02d}" for i in range(PRIORITY_CAP - 1)]
        self.roles(*names, "web-app-new")
        paths = [f"roles/{name}/{ROLE_FILE_TASKS_MAIN}" for name in names]
        result = priority_roles(paths, ["web-app-new"], self.roles_dir)
        self.assertEqual(len(result), PRIORITY_CAP)


if __name__ == "__main__":
    unittest.main()
