"""The pinned baudolo still restarts a hard-restart project it found stopped.

`--migrate` refuses the deploy's own backup while this holds
(infinito-nexus/core#3630, kevinveenbirkenbach/backup-docker-to-local#20).
Once the installed baudolo probes which projects run before its hard restart,
this test fails so the refusal goes instead of outliving its reason.
"""

from __future__ import annotations

import ast
import inspect
import re
import unittest

_TRACKING_ISSUE = "https://github.com/infinito-nexus/core/issues/3630"
_RUNNING = re.compile("running", re.IGNORECASE)
_DOCUMENTED = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def running_state_literals(source: str) -> list[str]:
    """
    Args:
        source: Python source of a baudolo module.

    Returns:
        The sorted, distinct string literals outside docstrings that name a
        running state.
    """
    tree = ast.parse(source)
    docstrings = {
        id(node.body[0].value)
        for node in ast.walk(tree)
        if isinstance(node, _DOCUMENTED)
        and node.body
        and isinstance(node.body[0], ast.Expr)
        and isinstance(node.body[0].value, ast.Constant)
        and isinstance(node.body[0].value.value, str)
    }
    return sorted(
        {
            node.value
            for node in ast.walk(tree)
            if isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings
            and _RUNNING.search(node.value)
        }
    )


class TestBaudoloHardRestart(unittest.TestCase):
    def test_the_detector_finds_a_running_state_probe(self) -> None:
        source = (
            '"""Restart the running projects."""\n'
            "def pick(name):\n"
            '    """Check whether it is running."""\n'
            '    return ["ps", "--status", "running", name]\n'
        )
        self.assertEqual(running_state_literals(source), ["running"])

    def test_the_detector_skips_docstrings(self) -> None:
        source = '"""Restart the running projects."""\nRESTART = ["down", "up"]\n'
        self.assertEqual(running_state_literals(source), [])

    def test_the_installed_baudolo_restarts_without_a_running_state_probe(
        self,
    ) -> None:
        from baudolo.backup import app, compose

        found = {
            module.__name__: running_state_literals(inspect.getsource(module))
            for module in (app, compose)
        }
        self.assertEqual(
            found,
            {app.__name__: [], compose.__name__: []},
            f"the installed baudolo probes the running state ({found}), so its "
            "hard restart may leave a stopped project stopped now. Once a release "
            "does, pin it in pyproject.toml, drop the MODE_BACKUP refusal of "
            "tasks/utils/constructor/preflight/networks/migrate.yml, the "
            "--skip-backup of scripts/tests/deploy/ci/dedicated.sh and the backup "
            f"step of docs/administration/deploy.md, then close {_TRACKING_ISSUE}",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
