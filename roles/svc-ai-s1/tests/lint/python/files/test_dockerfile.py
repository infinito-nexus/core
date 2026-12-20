from __future__ import annotations

import importlib
import shlex
import unittest
from itertools import pairwise

_unit = importlib.import_module(
    "roles.svc-ai-s1.tests.unit.python.files.test_dockerfile"
)
DOCKERFILE = _unit.DOCKERFILE
_final_stage = _unit._final_stage
_runtime_user = _unit._runtime_user


def _commands(run: str) -> list[list[str]]:
    """
    Args:
        run: the shell command of one RUN instruction.

    Returns:
        The argv of each ``&&`` step.
    """
    commands: list[list[str]] = [[]]
    for token in shlex.split(run):
        if token == "&&":
            commands.append([])
        else:
            commands[-1].append(token)
    return [command for command in commands if command]


def _useradd_uids() -> list[str | None]:
    uids = []
    for keyword, rest in _final_stage():
        if keyword != "RUN":
            continue
        for command in _commands(rest):
            if command[0] == "useradd":
                options = dict(pairwise(command[1:-1]))
                uids.append(options.get("--uid") or options.get("-u"))
    return uids


class TestRuntimeUser(unittest.TestCase):
    def _runtime(self) -> tuple[str, str]:
        runtime = _runtime_user()
        self.assertIsNotNone(runtime, f"{DOCKERFILE} sets no USER")
        return runtime

    def test_the_created_user_takes_the_runtime_uid(self) -> None:
        uid, _ = self._runtime()
        self.assertIn(uid, _useradd_uids())


if __name__ == "__main__":
    unittest.main()
