# covers: Makefile compose/stacks.yml
from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.stacks.declaration import load, resolve
from utils.stacks.makefile import make_calls, makefile_calls

WORKSPACE_BOOTSTRAP = (
    PROJECT_ROOT / "scripts" / "tests" / "workspace" / "base" / "04_bootstrap.sh"
)
WORKSPACE_DECLARE = 'make cache-declare ref="$(git rev-parse HEAD)"'
CACHE_STACK = "cache"


def _cache_starters(lines: list[str]) -> list[str]:
    """
    Args:
        lines: shell lines of a script.

    Returns:
        The make targets the lines run that compose/stacks.yml resolves to
        the cache stack, so they start or address the infra runner.
    """
    stacks, graph = load(), makefile_calls()
    return sorted(
        target
        for line in lines
        for target in make_calls(line)
        if CACHE_STACK in resolve(target, stacks, graph)
    )


def _starters_before_the_declare(lines: list[str]) -> list[str]:
    """
    Args:
        lines: shell lines of a workspace bootstrap script.

    Returns:
        The cache stack starters the lines run above the workspace declare.
    """
    return _cache_starters(lines[: lines.index(WORKSPACE_DECLARE)])


class TestWorkspaceBootstrap(unittest.TestCase):
    def test_the_fresh_ci_host_declares_its_own_head_before_any_call_starts_the_cache(
        self,
    ) -> None:
        lines = read_text(str(WORKSPACE_BOOTSTRAP)).splitlines()
        self.assertEqual(_starters_before_the_declare(lines), [])
        declare = lines.index(WORKSPACE_DECLARE)
        self.assertIn("compose-up", _cache_starters(lines[declare + 1 :]))

    def test_the_old_order_with_the_lint_bootstrap_above_the_declare_is_caught(
        self,
    ) -> None:
        self.assertEqual(
            _starters_before_the_declare(
                ["make environment-bootstrap", WORKSPACE_DECLARE]
            ),
            ["environment-bootstrap"],
        )


if __name__ == "__main__":
    unittest.main()
