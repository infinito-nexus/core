"""
Args:
    FAKE_WORLD: see ``_world.py``. A file that root shall own goes to whoever runs
        the test, and the world lists it under ``files_of_root``.
"""

import importlib.util
from pathlib import Path

from _world import world
from ansible.plugins import action

ROOT = {"owner": "root", "group": "root"}
SPEC = importlib.util.spec_from_file_location(
    "builtin_copy", Path(action.__file__).with_name("copy.py")
)
builtin_copy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(builtin_copy)


class ActionModule(builtin_copy.ActionModule):
    def run(self, tmp=None, task_vars=None):
        given = self._task.args
        if ROOT.items() <= given.items():
            self._task.args = {key: given[key] for key in given if key not in ROOT}
            with world() as held:
                held["files_of_root"].append(Path(given["dest"]).name)
        return super().run(tmp, task_vars)
