from __future__ import annotations

import importlib
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files_with_content
from utils.cache.yaml import load_yaml_str

_unit = importlib.import_module("tests.unit.python.tasks.utils.rbac.test_sync_callers")
COLLECT = _unit.COLLECT
SYNC = _unit.SYNC
_chains = _unit._chains
_params = _unit._params
_includes = _unit._includes
_scope = _unit._scope
_render = _unit._render
_reader_tasks = _unit._reader_tasks
TARGETS = _unit.TARGETS
READERS = _unit.READERS
SEARCH = _unit.SEARCH
LOGINS = _unit.LOGINS


def _roots() -> dict[str, list[tuple[dict, str]]]:
    roots = {}
    for path, content in iter_project_files_with_content(
        extensions=(".yml",), exclude_tests=True
    ):
        rel = Path(path).relative_to(PROJECT_ROOT).as_posix()
        if rel in TARGETS or not any(
            target.removeprefix("tasks/") in content for target in TARGETS
        ):
            continue
        includes = _includes(load_yaml_str(content))
        if includes:
            roots[rel] = includes
    return roots


class TestEveryIncludeOfTheMemberUtilsPassesItsParameters(unittest.TestCase):
    def test_every_include_passes_every_parameter_of_its_util(self) -> None:
        roots = _roots()
        self.assertTrue(roots)
        for util in (SYNC, COLLECT, *READERS):
            self.assertTrue(_params(util), util)
        for path, includes in roots.items():
            for task, target in includes:
                for via, _, _, missing in _chains(target, _scope(task), (path, target)):
                    with self.subTest(chain=" -> ".join(via)):
                        self.assertEqual(missing, [])

    def test_every_member_search_renders_along_every_include_chain(self) -> None:
        for path, includes in _roots().items():
            for task, target in includes:
                for via, util, scope, _missing in _chains(
                    target, _scope(task), (path, target)
                ):
                    if util not in READERS:
                        continue
                    for search in _reader_tasks(util):
                        with self.subTest(chain=" -> ".join(via), task=search["name"]):
                            no_log = _render(search["no_log"], scope)
                            self.assertIsInstance(no_log, bool)
                            if SEARCH not in search:
                                continue
                            attrs = _render(search[SEARCH]["attrs"], scope)
                            self.assertEqual(attrs[:4], LOGINS)
                            self.assertEqual(
                                _render(search[SEARCH]["base64_attributes"], scope),
                                attrs[4:],
                            )


if __name__ == "__main__":
    unittest.main()
