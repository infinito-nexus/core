"""Require that the output of one command reaches the shell of another as data.

Args of the rule: every ``{{ ... }}`` of a ``shell`` task under ``roles/*/tasks``
and ``roles/*/handlers`` that reads ``.stdout``, ``.stdout_lines`` or ``.stderr``
of a registered result ends in ``quote``, ``int`` or ``b64encode``.
"""

from __future__ import annotations

import re
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
from utils.cache.files import iter_project_files
from utils.cache.yaml import load_yaml_any, load_yaml_str

if TYPE_CHECKING:
    from collections.abc import Iterator

_EXPRESSION = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)
_OUTPUT = re.compile(r"\.(?:stdout|stdout_lines|stderr)\b")
_SAFE = re.compile(r"\|\s*(?:quote|int|b64encode)\b|map\(\s*['\"]quote['\"]\s*\)")
_SHELL = ("shell", "ansible.builtin.shell")
_BLOCKS = ("block", "rescue", "always")


def _tasks(node: object) -> Iterator[dict]:
    if isinstance(node, list):
        for entry in node:
            yield from _tasks(entry)
    elif isinstance(node, dict):
        yield node
        for key in _BLOCKS:
            if key in node:
                yield from _tasks(node[key])


def _command(task: dict) -> str:
    for module in _SHELL:
        if module in task:
            body = task[module]
            return str(body["cmd"]) if isinstance(body, dict) else str(body)
    return ""


def _unquoted(document: object) -> list[str]:
    return [
        f"{task['name']}: {expression.strip()}"
        for task in _tasks(document)
        for expression in _EXPRESSION.findall(_command(task))
        if _OUTPUT.search(expression) and not _SAFE.search(expression)
    ]


class TestCommandOutputIsQuoted(unittest.TestCase):
    def test_no_shell_task_reads_command_output_bare(self) -> None:
        findings = [
            f"{rel}: {finding}"
            for path in iter_project_files(extensions=(".yml",))
            if (rel := Path(path).relative_to(PROJECT_ROOT).as_posix()).startswith(
                "roles/"
            )
            and ("/tasks/" in rel or "/handlers/" in rel)
            for finding in _unquoted(load_yaml_any(path, default_if_missing=[]))
        ]
        self.assertEqual(
            findings,
            [],
            "A shell reads this output as code. Pipe it through quote, or through "
            "int when it is a number.",
        )

    def test_a_bare_output_is_found_and_a_quoted_one_is_not(self) -> None:
        planted = load_yaml_str(
            "tasks:\n"
            "  - name: outer\n"
            "    block:\n"
            "      - {name: bare, shell: 'x {{ a.stdout | trim }}'}\n"
            "      - {name: lines, ansible.builtin.shell: {cmd: 'x {{ a.stdout_lines | first }}'}}\n"
            "      - {name: quoted, shell: 'x {{ a.stdout | trim | quote }}'}\n"
            "      - {name: number, shell: 'x {{ a.stdout | int }}'}\n"
        )["tasks"]
        self.assertEqual(
            _unquoted(planted),
            ["bare: a.stdout | trim", "lines: a.stdout_lines | first"],
        )


if __name__ == "__main__":
    unittest.main()
