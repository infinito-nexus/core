"""A branch on the deployment mode covers every mode the code can run in.

``not IS_SWARM_MODE`` and ``x if IS_SWARM_MODE else y`` were exact while there
were two modes. With a third one they send kubernetes down the compose path
without an error. Code that kubernetes mode reaches therefore names it: the
branch mentions ``IS_KUBERNETES_MODE`` or ``IS_CLUSTER_MODE``.

Kubernetes mode reaches a role with ``modes.kubernetes.enabled: true`` and the
code that belongs to no deployable role: ``group_vars``, ``tasks`` and the
roles without the toggle. Enabling a role is what puts it in scope.

Python readers pass the mode through ``require_arm`` or ``require_stack_mode``
from ``utils/modes.py``, or name ``KUBERNETES`` themselves.

Per-line opt-out: ``nocheck: deployment-mode-exhaustive`` on the offending line
or the line above, with the reason the line is never reached in that mode.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path

from utils.annotations.suppress import is_suppressed_at
from utils.cache.files import iter_project_files_with_content
from utils.modes import KUBERNETES
from utils.roles.meta_lookup import get_role_declared_modes, get_role_mode_enabled

from . import PROJECT_ROOT

_RULE = "deployment-mode-exhaustive"
_MODE = r"(?:IS_(?:COMPOSE|SWARM)_MODE|compose_mode\b|DEPLOYMENT_MODE)"
_NEGATED = re.compile(rf"not\s*\(*\s*{_MODE}|{_MODE}\s*!=")
_TWO_WAY = re.compile(rf"\bif\b[^%}}]*{_MODE}[^%}}]*\belse\b")
_COVERED = re.compile(r"IS_(?:KUBERNETES|CLUSTER)_MODE")
_PYTHON_BRANCH = re.compile(
    r"mode\w*\)?(?:\.lower\(\))? *[!=]= *[\"'](?:compose|swarm)[\"']"
    r"|[\"'](?:compose|swarm)[\"'] *[!=]= *\w*mode\b"
    r"|mode (?:not )?in [\[({] *[\"'](?:compose|swarm)[\"']"
    r"|DEPLOYMENT_MODE[\"'][^()\n]*[\])] *[!=]= *[\"'](?:compose|swarm)[\"']"
    r"|[\"'](?:compose|swarm)[\"'] (?:not )?in \w*modes?\b"
)
_PYTHON_GUARD = re.compile(r"\brequire_arm\(|\brequire_stack_mode\(|\bKUBERNETES\b")
_PYTHON_ROOTS = ("plugins/", "utils/")


def is_uncovered(line: str) -> bool:
    """
    Args:
        line: one line of a YAML file or a Jinja template.

    Returns:
        Whether the line branches on the mode and leaves kubernetes unnamed.
    """
    if _COVERED.search(line):
        return False
    return bool(_NEGATED.search(line) or _TWO_WAY.search(line))


def reached_by_kubernetes(relative: str) -> bool:
    """
    Args:
        relative: a path relative to the repository root.

    Returns:
        Whether kubernetes mode runs the file.
    """
    parts = Path(relative).parts
    if parts[0] != "roles":
        return True
    role = PROJECT_ROOT / "roles" / parts[1]
    if KUBERNETES not in get_role_declared_modes(role):
        return True
    return get_role_mode_enabled(role, mode=KUBERNETES)


class TestDeploymentModeExhaustive(unittest.TestCase):
    def test_every_reached_branch_names_kubernetes(self) -> None:
        findings: list[str] = []
        for path, content in iter_project_files_with_content(
            extensions=(".yml", ".yaml", ".j2"), exclude_tests=True
        ):
            relative = Path(path).relative_to(PROJECT_ROOT).as_posix()
            lines = content.splitlines()
            uncovered = [n for n, line in enumerate(lines, 1) if is_uncovered(line)]
            if not uncovered or not reached_by_kubernetes(relative):
                continue
            findings.extend(
                f"- {relative}:{number}: {lines[number - 1].strip()}"
                for number in uncovered
                if not is_suppressed_at(lines, number, _RULE, mode="same-or-above")
            )
        self.assertEqual(
            findings,
            [],
            "these branches send kubernetes mode down another mode's path; name "
            "IS_KUBERNETES_MODE, or use IS_CLUSTER_MODE where swarm and "
            "kubernetes behave the same:\n" + "\n".join(findings),
        )

    def test_every_python_reader_guards_the_mode(self) -> None:
        findings = [
            relative
            for path, content in iter_project_files_with_content(
                extensions=(".py",), exclude_tests=True
            )
            if (relative := Path(path).relative_to(PROJECT_ROOT).as_posix()).startswith(
                _PYTHON_ROOTS
            )
            and _PYTHON_BRANCH.search(content)
            and not _PYTHON_GUARD.search(content)
            and not any(
                is_suppressed_at(
                    content.splitlines(), number, _RULE, mode="same-or-above"
                )
                for number, line in enumerate(content.splitlines(), 1)
                if _PYTHON_BRANCH.search(line)
            )
        ]
        self.assertEqual(
            findings,
            [],
            "these modules compare the deployment mode without a guard for a mode "
            "they do not cover; call utils.modes.require_arm:\n" + "\n".join(findings),
        )


class TestTheMatcher(unittest.TestCase):
    def test_a_python_comparison_is_a_branch(self) -> None:
        for line in (
            'if mode == "compose":',
            'if "swarm" == deployment_mode:',
            'if mode not in ("compose", "swarm"):',
            'if variables.get("DEPLOYMENT_MODE") == "compose" or x in (',
            'if variables.get("DEPLOYMENT_MODE", "compose") != "swarm":',
            "if vars_['DEPLOYMENT_MODE'] == 'swarm':",
            'if role not in groups or "swarm" in modes:',
        ):
            with self.subTest(line):
                self.assertTrue(_PYTHON_BRANCH.search(line))

    def test_a_python_line_that_only_reads_the_mode_is_no_branch(self) -> None:
        for line in (
            'mode = vars_.get("DEPLOYMENT_MODE", "compose")',
            'swarm = variables.get("swarm") or {}',
            'files.get("compose")',
        ):
            with self.subTest(line):
                self.assertFalse(_PYTHON_BRANCH.search(line))

    def test_a_negation_is_uncovered(self) -> None:
        for line in (
            "when: not IS_SWARM_MODE",
            "when: not (IS_SWARM_MODE | bool)",
            "{% if compose_mode != 'swarm' %}",
        ):
            with self.subTest(line):
                self.assertTrue(is_uncovered(line))

    def test_a_two_way_expression_is_uncovered(self) -> None:
        self.assertTrue(is_uncovered('x: "{{ a if IS_SWARM_MODE else b }}"'))

    def test_a_one_way_gate_is_covered(self) -> None:
        self.assertFalse(is_uncovered("when: IS_SWARM_MODE"))

    def test_a_branch_that_names_kubernetes_is_covered(self) -> None:
        self.assertFalse(
            is_uncovered('x: "{{ a if IS_SWARM_MODE or IS_KUBERNETES_MODE else b }}"')
        )


if __name__ == "__main__":
    unittest.main()
