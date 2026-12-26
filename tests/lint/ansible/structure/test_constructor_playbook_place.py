# covers: playbook*.yml playbooks/** plugins/lookup/path_absolute.py
"""A playbook that merges the variables of a deploy lies where the roles are found."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any

from plugins.lookup.path_absolute import LookupModule
from utils.cache.files import iter_project_files
from utils.cache.yaml import dump_yaml, load_yaml_any

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

CONSTRUCTOR = "tasks/utils/constructor/variables.yml"
SECTIONS = ("pre_tasks", "tasks", "post_tasks")
INCLUDES = ("ansible.builtin.include_tasks", "include_tasks")


def included(tasks: Any) -> Iterator[str]:
    """
    Args:
        tasks: the tasks of a play or of a block.

    Returns:
        The files they include.
    """
    for task in tasks or []:
        yield from (str(task[key]) for key in INCLUDES if key in task)
        yield from included(task.get("block"))


def misplaced(playbook: Path, root: Path) -> bool:
    """
    Args:
        playbook: a YAML file.
        root: the folder that holds ``roles`` and ``tasks``.

    Returns:
        Whether it merges the variables of a deploy from a place where
        ``path_absolute`` does not find the roles.
    """
    plays = load_yaml_any(str(playbook))
    merges = any(
        (playbook.parent / target).resolve() == (root / CONSTRUCTOR).resolve()
        for play in (plays if isinstance(plays, list) else [])
        if isinstance(play, dict)
        for section in SECTIONS
        for target in included(play.get(section))
    )
    found = LookupModule().run(["roles"], {"playbook_dir": str(playbook.parent)})
    return merges and Path(found[0]) != root / "roles"


class TestConstructorPlaybookPlace(unittest.TestCase):
    def test_every_playbook_finds_the_roles(self) -> None:
        files = iter_project_files(
            extensions=(".yml",), globs=("playbook*.yml", "playbooks/**")
        )
        wrong = [
            str(Path(name).relative_to(PROJECT_ROOT))
            for name in sorted(files)
            if misplaced(Path(name), PROJECT_ROOT)
        ]
        self.assertEqual([], wrong, "move these playbooks to the top level")

    def test_only_a_playbook_in_a_subfolder_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "playbooks/lab").mkdir(parents=True)
            for name, target, expected in (
                ("playbook-x.yml", CONSTRUCTOR, False),
                ("playbooks/lab/x.yml", f"../../{CONSTRUCTOR}", True),
                ("playbooks/lab/y.yml", "../../tasks/utils/apt/ready.yml", False),
            ):
                task = {"block": [{"ansible.builtin.include_tasks": target}]}
                dump_yaml(root / name, [{"hosts": "all", "pre_tasks": [task]}])
                with self.subTest(name=name):
                    self.assertEqual(expected, misplaced(root / name, root))


if __name__ == "__main__":
    unittest.main()
