"""The pinned baudolo still restarts a hard-restart project the migration tore down.

`--migrate` refuses the deploy's own backup while this holds
(infinito-nexus/core#3630, kevinveenbirkenbach/backup-docker-to-local#20).
Once the installed baudolo asks `compose ps` about a project before its hard
restart, this test fails so the refusal goes instead of outliving its reason.
"""

from __future__ import annotations

import ast
import inspect
import re
import unittest

_TRACKING_ISSUE = "https://github.com/infinito-nexus/core/issues/3630"
_COMPOSE_PS = re.compile(r"\bps\b")
_DOCUMENTED = (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)


def compose_ps_literals(source: str) -> list[str]:
    """
    Args:
        source: Python source of a baudolo module.

    Returns:
        The sorted, distinct string literals outside docstrings that hold a
        `ps` word.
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
            and _COMPOSE_PS.search(node.value)
        }
    )


class TestBaudoloHardRestart(unittest.TestCase):
    def test_the_detector_finds_a_compose_ps_probe(self) -> None:
        source = (
            '"""Ask compose ps before the restart."""\n'
            "def pick(name):\n"
            '    """Ask compose ps about one project."""\n'
            '    print(f"compose ps exited in {name}")\n'
            '    return ["ps", "--all", "--quiet", name]\n'
        )
        self.assertEqual(compose_ps_literals(source), ["compose ps exited in ", "ps"])

    def test_the_detector_skips_docstrings_and_longer_words(self) -> None:
        source = '"""Ask compose ps first."""\nRESTART = ["down", "up", "dumps"]\n'
        self.assertEqual(compose_ps_literals(source), [])

    def test_the_installed_baudolo_restarts_without_a_compose_ps_probe(
        self,
    ) -> None:
        from baudolo.backup import app, compose

        found = {
            module.__name__: compose_ps_literals(inspect.getsource(module))
            for module in (app, compose)
        }
        self.assertEqual(
            found,
            {app.__name__: [], compose.__name__: []},
            f"the installed baudolo asks compose ps before its hard restart "
            f"({found}), so it may leave a torn-down project down now. Once a "
            "release does, pin it in pyproject.toml, drop the MODE_BACKUP refusal of "
            "tasks/utils/constructor/preflight/networks/migrate.yml, the "
            "--skip-backup of scripts/tests/deploy/ci/dedicated.sh and the backup "
            f"step of docs/administration/deploy.md, then close {_TRACKING_ISSUE}",
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
