from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.meta.roles.applications.resolution.affected import __main__ as affected_main
from cli.meta.roles.applications.resolution.combined import repo_paths
from cli.meta.roles.applications.resolution.official import __main__ as official
from utils.cache.yaml import dump_yaml
from utils.roles.mapping import ROLE_FILE_META_MAIN, ROLE_FILE_VARS_MAIN

ALPHA = "web-app-cst-alpha"
BETA = "web-app-cst-beta"


def _entry(version: str) -> str:
    return (
        f"  url: https://example.org/role.git\n"
        f"  version: {version}\n"
        f"  commit: {'a' * 40}\n"
        f"  path: roles/role\n"
    )


BASE = f"{ALPHA}:\n{_entry('v1.0.0')}{BETA}:\n{_entry('v1.0.0')}"
HEAD = f"{ALPHA}:\n{_entry('v1.1.0')}{BETA}:\n{_entry('v1.0.0')}"


def _mk_app_role(root: Path, role: str, deps: list[str] | None = None) -> None:
    role_dir = root / "roles" / role
    (role_dir / "vars").mkdir(parents=True)
    (role_dir / "meta").mkdir()
    (role_dir / ROLE_FILE_VARS_MAIN).write_text(
        f"application_id: {role}\n", encoding="utf-8"
    )
    if deps:
        dump_yaml(role_dir / ROLE_FILE_META_MAIN, {"dependencies": deps})


class TestOfficialSeeds(unittest.TestCase):
    def test_changed_entry_and_its_dependent_are_selected(self) -> None:
        changed, removed = official.changed_entries(
            official.parse_registry(BASE), official.parse_registry(HEAD)
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _mk_app_role(root, ALPHA)
            _mk_app_role(root, BETA)
            _mk_app_role(root, "web-app-consumer", [ALPHA])
            _mk_app_role(root, "web-app-bystander", [BETA])
            with patch.object(repo_paths, "PROJECT_ROOT", root):
                selection = affected_main.affected_selection(changed)

        self.assertEqual(removed, [])
        self.assertEqual(selection, ["web-app-consumer", ALPHA])

    def test_added_entry_is_a_seed_and_unchanged_entry_is_not(self) -> None:
        head = f"{HEAD}web-app-cst-gamma:\n{_entry('v0.1.0')}"
        self.assertEqual(
            official.changed_entries(
                official.parse_registry(BASE), official.parse_registry(head)
            ),
            ([ALPHA, "web-app-cst-gamma"], []),
        )

    def test_reformatted_manifest_changes_no_entry(self) -> None:
        self.assertEqual(
            official.changed_entries(
                official.parse_registry(BASE),
                official.parse_registry(f"---\n# reordered\n{BASE}"),
            ),
            ([], []),
        )

    def test_removed_entry_is_reported(self) -> None:
        self.assertEqual(
            official.changed_entries(
                official.parse_registry(BASE),
                official.parse_registry(f"{ALPHA}:\n{_entry('v1.0.0')}"),
            ),
            ([], [BETA]),
        )

    def test_missing_manifest_lists_nothing(self) -> None:
        self.assertEqual(official.parse_registry(""), {})

    def test_non_mapping_manifest_is_refused(self) -> None:
        with self.assertRaises(TypeError):
            official.parse_registry("- web-app-cst-alpha\n")

    def test_main_exits_one_on_an_unparsable_manifest(self) -> None:
        texts = {"base": BASE, "HEAD": "web-app-cst-alpha: [\n"}
        with patch.object(official, "_manifest_at", texts.__getitem__):
            self.assertEqual(
                official.main(["--base", "base", "--head", "HEAD"]),
                official.EXIT_INVALID_MANIFEST,
            )

    def test_main_exits_two_on_a_removed_entry(self) -> None:
        texts = {"base": BASE, "HEAD": f"{ALPHA}:\n{_entry('v1.0.0')}"}
        with patch.object(official, "_manifest_at", texts.__getitem__):
            self.assertEqual(
                official.main(["--base", "base", "--head", "HEAD"]),
                official.EXIT_REMOVED_ENTRY,
            )


if __name__ == "__main__":
    unittest.main()
