# covers: meta/distros.yml
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.meta.roles.applications.resolution.affected.users import application_users
from cli.meta.roles.applications.resolution.combined import repo_paths
from utils.cache import files
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import (
    ROLE_FILE_DEFAULTS_MAIN,
    ROLE_FILE_META_MAIN,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_TASKS_MAIN,
    ROLE_FILE_VARS_MAIN,
)

SEED = "sys-seed"
APPLICATION = "web-app-user"


class TestApplicationUsers(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for module in (repo_paths, files):
            patcher = patch.object(module, "PROJECT_ROOT", self.root)
            patcher.start()
            self.addCleanup(patcher.stop)
        for role in (SEED, "sys-helper", APPLICATION, "web-app-other"):
            (self.root / "roles" / role).mkdir(parents=True)
        for role in (APPLICATION, "web-app-other"):
            self._write(f"roles/{role}/{ROLE_FILE_VARS_MAIN}", {"application_id": role})

    def _write(self, rel: str, payload) -> None:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(payload, str):
            path.write_text(payload, encoding="utf-8")
        else:
            dump_yaml(path, payload)

    def _users(self, *seeds: str) -> set[str] | None:
        return application_users(self.root / "roles", set(seeds))

    def test_every_way_to_name_the_seed_makes_a_user(self) -> None:
        ways = {
            "include": (
                ROLE_FILE_TASKS_MAIN,
                [{"include_role": {"name": SEED}, "when": "flag | bool"}],
            ),
            "dependency": (ROLE_FILE_META_MAIN, {"dependencies": [{"role": SEED}]}),
            "path": ("templates/unit.j2", f"{{% include 'roles/{SEED}/x.j2' %}}\n"),
            "quoted name": ("files/run.py", f'ROLE = "{SEED}"\n'),
            "bare value": (ROLE_FILE_DEFAULTS_MAIN, {"wanted_roles": [SEED]}),
        }
        for label, (rel, payload) in ways.items():
            with self.subTest(label):
                self._write(f"roles/{APPLICATION}/{rel}", payload)
                self.assertEqual(self._users(SEED), {APPLICATION})
                (self.root / "roles" / APPLICATION / rel).unlink()
                files._all_project_files.cache_clear()
                files._read_cached.cache_clear()

    def test_a_user_behind_another_helper_is_found(self) -> None:
        self._write(
            f"roles/sys-helper/{ROLE_FILE_TASKS_MAIN}",
            [{"include_role": {"name": SEED}}],
        )
        self._write(
            f"roles/{APPLICATION}/{ROLE_FILE_TASKS_MAIN}",
            [{"include_role": {"name": "sys-helper"}}],
        )
        self.assertEqual(self._users(SEED), {APPLICATION})

    def test_shared_code_on_the_way_forbids_the_narrowing(self) -> None:
        self._write(
            f"roles/{APPLICATION}/{ROLE_FILE_TASKS_MAIN}",
            [{"include_role": {"name": SEED}}],
        )
        self._write(
            f"roles/sys-helper/{ROLE_FILE_TASKS_MAIN}",
            [{"include_role": {"name": SEED}}],
        )
        for label, rel, payload in (
            ("the seed", ROLE_FILE_TASKS_MAIN, [{"include_role": {"name": SEED}}]),
            ("a helper", "utils/load.py", 'ROLE = "sys-helper"\n'),
            (
                "a computed name",
                "tasks/load.yml",
                [{"include_role": {"name": "sys-{{ kind }}"}}],
            ),
        ):
            with self.subTest(label):
                self._write(rel, payload)
                self.assertIsNone(self._users(SEED))
                (self.root / rel).unlink()
                files._all_project_files.cache_clear()

    def test_shared_code_naming_the_application_keeps_the_narrowing(self) -> None:
        self._write(
            f"roles/{APPLICATION}/{ROLE_FILE_TASKS_MAIN}",
            [{"include_role": {"name": SEED}}],
        )
        self._write("utils/load.py", f'ROLE = "{APPLICATION}"\n')
        self.assertEqual(self._users(SEED), {APPLICATION})

    def test_a_seed_without_an_application_is_not_narrowed(self) -> None:
        self._write(
            f"roles/{APPLICATION}/{ROLE_FILE_META_SERVICES}",
            {APPLICATION: {"run_after": [SEED]}},
        )
        self._write(f"roles/{APPLICATION}/README.md", f"Like `roles/{SEED}/`.\n")
        self.assertIsNone(self._users(SEED))

    def test_one_open_seed_opens_the_whole_set(self) -> None:
        self._write(
            f"roles/{APPLICATION}/{ROLE_FILE_TASKS_MAIN}",
            [{"include_role": {"name": SEED}}],
        )
        self.assertIsNone(self._users(SEED, "sys-helper"))


if __name__ == "__main__":
    unittest.main()
