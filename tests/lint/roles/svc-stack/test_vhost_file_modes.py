from __future__ import annotations

import importlib
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, iter_project_files_with_content
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "tests.unit.python.roles.svc-stack.test_vhost_file_modes"
)
ROLES = _unit.ROLES
VHOST = _unit.VHOST
REDIRECT = _unit.REDIRECT
WRITER = _unit.WRITER
_walk = _unit._walk

SERVERS_MARKERS = ("files.domain", "configuration.servers")


def _role_tasks():
    for name, _content in sorted(
        iter_project_files_with_content(extensions=(".yml",), exclude_tests=True)
    ):
        path = Path(name)
        if path.is_relative_to(ROLES) and "tasks" in path.parts:
            yield path, list(_walk(load_yaml_any(str(path))))


class TestEveryServersConfigIsRootOnly(unittest.TestCase):
    def test_every_servers_writer_is_exercised_here(self):
        writers = set()
        other_writers = []
        for path, tasks in _role_tasks():
            for task in tasks:
                if WRITER in task:
                    writers.add(path)
                dests = [
                    str(args.get("dest", ""))
                    for args in task.values()
                    if isinstance(args, dict)
                ]
                if any(m in dest for dest in dests for m in SERVERS_MARKERS):
                    other_writers.append(str(path.relative_to(PROJECT_ROOT)))
        self.assertEqual(writers, {VHOST, REDIRECT})
        self.assertEqual(other_writers, [])


if __name__ == "__main__":
    unittest.main()
