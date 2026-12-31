# covers: utils/lint/ansible_lint.py
"""``utils.lint.ansible_lint`` keeps every file and role ansible-lint would lint."""

from __future__ import annotations

import contextlib
import io
import logging
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

from utils.lint import ansible_lint as module
from utils.roles.mapping import ROLE_FILE_META_MAIN, ROLE_FILE_TASKS_MAIN

FILES = (
    "playbook.yml",
    f"roles/web-app-one/{ROLE_FILE_TASKS_MAIN}",
    f"roles/web-app-one/{ROLE_FILE_META_MAIN}",
    "roles/web-app-one/files/nested/deep.yml",
    f"roles/web-app-two/{ROLE_FILE_TASKS_MAIN}",
    f"roles/web-app-two-suffix/{ROLE_FILE_TASKS_MAIN}",
    "roles/plain/notes.yml",
    "group_vars/all/one.yml",
)


class Lintable:
    def __init__(self, name) -> None:
        self.path = Path(name).resolve().relative_to(Path.cwd())
        self.name = str(self.path)
        in_roles = self.path.parent.name == "roles"
        self.kind = "role" if in_roles and self.path.is_dir() else "yaml"

    def __eq__(self, other) -> bool:
        return self.name == other.name and self.kind == other.kind

    def __hash__(self) -> int:
        return hash((self.name, self.kind))

    def _guess_kind(self) -> None:
        raise NotImplementedError


def find_role_dir(path):
    if path.parts[0] != "roles":
        return None
    role = Path(*path.parts[:2])
    return role if (role / "tasks").is_dir() or (role / "meta").is_dir() else None


def names(lintables):
    return sorted((item.name, item.kind) for item in lintables)


class TestLinearScans(unittest.TestCase):
    def setUp(self) -> None:
        tree = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(contextlib.chdir(tree))
        for name in FILES:
            path = tree / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("---\n")
        (tree / "linked.yml").symlink_to(f"roles/web-app-two/{ROLE_FILE_TASKS_MAIN}")
        (tree / "roles/web-app-one/files/out.yml").symlink_to(tree / "playbook.yml")
        self.discovered = [*FILES, "linked.yml", "roles/web-app-one/files/out.yml"]
        self.discover = unittest.mock.Mock(return_value=self.discovered)
        self.file_utils = types.SimpleNamespace(
            Lintable=Lintable,
            discover_lintables=self.discover,
            find_role_dir=find_role_dir,
            options=object(),
            _logger=logging.getLogger("test_ansible_lint"),
        )

    def assert_expansion(self, start: list[str], added: list[str]) -> None:
        """
        Args:
            start: what the run is asked to lint.
            added: the files below the directories among them.
        """
        found = {Lintable(name) for name in start}
        module.expand_dirs(self.file_utils)(found)
        self.assertEqual(
            names(found), names({Lintable(name) for name in [*start, *added]})
        )

    def test_a_role_directory_brings_in_every_file_below_it(self) -> None:
        with self.assertLogs("test_ansible_lint", "WARNING") as logs:
            self.assert_expansion(["roles/web-app-one"], list(FILES[1:4]))
        self.assertIn("3 more file(s)", logs.output[0])

    def test_every_given_directory_brings_in_its_files(self) -> None:
        with self.assertLogs("test_ansible_lint", "WARNING"):
            self.assert_expansion(["group_vars", "roles/plain"], list(FILES[-2:]))

    def test_a_linked_file_counts_where_its_target_lies(self) -> None:
        with self.assertLogs("test_ansible_lint", "WARNING") as logs:
            self.assert_expansion(["roles/web-app-two"], [FILES[4]])
        self.assertIn("1 more file(s)", logs.output[0])

    def test_a_tree_held_already_gains_nothing(self) -> None:
        with self.assertNoLogs("test_ansible_lint", "WARNING"):
            self.assert_expansion([*self.discovered, "roles/web-app-one"], [])

    def test_no_directory_skips_the_discovery(self) -> None:
        self.assert_expansion(["playbook.yml"], [])
        self.discover.assert_not_called()

    def test_every_role_of_the_files_is_added_once_in_order(self) -> None:
        found = [Lintable(name) for name in self.discovered]
        files = [item.name for item in found]
        module.extend_roles(self.file_utils)(found)
        self.assertEqual(
            [item.name for item in found],
            [
                *files,
                "roles/web-app-one",
                "roles/web-app-two",
                "roles/web-app-two-suffix",
            ],
        )

    def test_a_role_held_already_is_not_added_again(self) -> None:
        held = [Lintable("roles/web-app-one"), Lintable(FILES[1])]
        module.extend_roles(self.file_utils)(held)
        self.assertEqual(len(held), 2)


class TestInstall(unittest.TestCase):
    def setUp(self) -> None:
        def original(lintables):
            return lintables

        self.original = original
        self.file_utils = types.ModuleType("ansiblelint.file_utils")
        self.file_utils.Lintable = Lintable
        self.file_utils.expand_dirs_in_lintables = original
        self.file_utils.path_is_inside = original
        self.file_utils.find_role_dir = find_role_dir
        self.file_utils.kind_from_path = original
        self.file_utils.normpath_path = original
        self.runner = types.ModuleType("ansiblelint.runner")
        self.runner.Runner = Lintable
        self.runner.expand_dirs_in_lintables = original
        self.runner.extend_with_roles = original
        self.utils = types.ModuleType("ansiblelint.utils")
        self.utils.extend_with_roles = original
        self.utils.get_lintables = original
        package = types.ModuleType("ansiblelint")
        package.file_utils = self.file_utils
        package.runner = self.runner
        package.utils = self.utils
        self.enterContext(
            unittest.mock.patch.dict(
                sys.modules,
                {
                    "ansiblelint": package,
                    "ansiblelint.file_utils": self.file_utils,
                    "ansiblelint.runner": self.runner,
                    "ansiblelint.utils": self.utils,
                },
            )
        )

    def test_the_verified_source_gets_the_linear_scans(self) -> None:
        digest = module.source_digest(self.file_utils, self.runner, self.utils)
        with unittest.mock.patch.multiple(
            module,
            VERIFIED=digest,
            expand_dirs=lambda _: "expand",
            extend_roles=lambda _: "extend",
        ):
            self.assertEqual(module.install(), "")
        self.assertEqual(self.scans(), ["expand", "expand", "extend", "extend"])

    def scans(self) -> list:
        return [
            self.file_utils.expand_dirs_in_lintables,
            self.runner.expand_dirs_in_lintables,
            self.runner.extend_with_roles,
            self.utils.extend_with_roles,
        ]

    def assert_the_original_scans_stay(self) -> None:
        self.assertEqual(self.scans(), [self.original] * 4)

    def test_an_unknown_source_keeps_the_original_scans(self) -> None:
        digest = module.source_digest(self.file_utils, self.runner, self.utils)
        self.assertIn(digest, module.install())
        self.assert_the_original_scans_stay()

    def test_a_missing_function_keeps_the_original_scans(self) -> None:
        del self.file_utils.path_is_inside
        self.assertIn("path_is_inside", module.install())
        self.assert_the_original_scans_stay()

    def test_a_missing_module_keeps_the_original_scans(self) -> None:
        del sys.modules["ansiblelint.runner"]
        del sys.modules["ansiblelint"].runner
        self.assertIn("'runner'", module.install())
        self.assert_the_original_scans_stay()

    def test_the_console_script_runs_with_its_own_arguments(self) -> None:
        directory = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        script = directory / "ansible-lint"
        script.write_text(
            "import sys\nprint(__name__, sys.argv, sys.path[0])\nsys.exit(3)\n"
        )
        out = io.StringIO()
        with (
            unittest.mock.patch.object(sys, "argv", ["launcher"]),
            unittest.mock.patch.object(sys, "path", [str(Path.cwd()), *sys.path[1:]]),
            contextlib.redirect_stdout(out),
            self.assertRaises(SystemExit) as stopped,
        ):
            module.main([str(script), "--offline", "roles/web-app-one"])
        self.assertEqual(stopped.exception.code, 3)
        warned, ran = out.getvalue().splitlines()
        self.assertIn("original, slower file scans (digest ", warned)
        self.assertEqual(
            ran,
            f"__main__ {[str(script), '--offline', 'roles/web-app-one']} {directory}",
        )


if __name__ == "__main__":
    unittest.main()
