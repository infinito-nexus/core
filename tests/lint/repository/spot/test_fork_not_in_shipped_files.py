# covers: **
"""Keep the fork of an official role out of the files core ships.

``applications.<role>.fork`` in an inventory swaps an official role for the
copy of one account, which core neither pinned nor verified. In a file core
ships, such as a bundle, an example or the development inventory, it would
swap that role for everybody who uses the file. The registry
``meta/official_roles.yml`` stays the only place core names a role's source.

Scope: every ``.yml`` and ``.yaml`` file of the repository, and every Jinja
template of one under ``inventories/``.
"""

from __future__ import annotations

import re
import unittest
from typing import TYPE_CHECKING, Any

from utils.cache.files import read_text, repository_files
from utils.cache.yaml import load_yaml_all_str
from utils.roles.custom import FORK_KEY, MANIFEST_FILE

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

APPLICATIONS = "applications"

_STATEMENT_OR_TAG = re.compile(r"(?:\[%|{%).*?(?:%\]|%})|(?<![\w!])!\w+")
_EXPRESSION = re.compile(r"{{.*?}}")


def _is_shipped_yaml(rel: str) -> bool:
    if rel.endswith((".yml", ".yaml")):
        return True
    return rel.startswith("inventories/") and rel.endswith((".yml.j2", ".yaml.j2"))


def forked_roles(node: Any) -> Iterator[str]:
    """Args:
        node: a parsed YAML value.

    Yields:
        Each role an ``applications`` mapping at any depth of *node* forks.
    """
    if isinstance(node, list):
        for item in node:
            yield from forked_roles(item)
    if not isinstance(node, dict):
        return
    applications = node.get(APPLICATIONS)
    if isinstance(applications, dict):
        for role, values in applications.items():
            if isinstance(values, dict) and FORK_KEY in values:
                yield str(role)
    for value in node.values():
        yield from forked_roles(value)


def forks_in(text: str) -> list[str]:
    """Args:
        text: a YAML file, which may hold local tags, or a Jinja template of
            one.

    Returns:
        The roles *text* forks.
    """
    if APPLICATIONS not in text or FORK_KEY not in text:
        return []
    plain = _EXPRESSION.sub("jinja", _STATEMENT_OR_TAG.sub("", text))
    return list(forked_roles(load_yaml_all_str(plain)))


class TestForkNotInShippedFiles(unittest.TestCase):
    def test_no_shipped_file_runs_an_official_role_from_a_fork(self) -> None:
        findings = [
            f"{rel}: {APPLICATIONS}.{role}.{FORK_KEY}"
            for rel in repository_files()
            if _is_shipped_yaml(rel)
            for role in forks_in(read_text(str(PROJECT_ROOT / rel)))
        ]
        self.assertEqual(
            [],
            findings,
            f"A {FORK_KEY} entry belongs into the inventory of whoever runs the "
            f"fork, never into a file core ships; {MANIFEST_FILE} names the source "
            "of every official role. Delete the entry.",
        )

    def test_a_fork_entry_is_found_at_any_depth(self) -> None:
        entry = f"{FORK_KEY}: {{version: v1.1.0}}"
        for text in (
            f"applications:\n  web-app-demo:\n    {entry}\n",
            f"---\nall:\n  vars:\n    applications:\n      web-app-demo: {{{entry}}}\n",
            f"- hosts: all\n  vars:\n    applications:\n      web-app-demo:\n        {entry}\n",
            f"a: 1\n---\napplications:\n[% if x %]\n  web-app-demo:\n    {entry}\n[% endif %]\n",
            f"applications:\n  web-app-demo:\n    [% if x %]{entry}[% endif %]\n",
            f"applications:\n  web-app-demo:\n    a: {{{{ b }}}}\n    {entry}\n",
            "applications:\n  web-app-demo:\n    fork:\n      version: !unsafe v1.1.0\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(["web-app-demo"], forks_in(text))

    def test_a_service_called_fork_is_no_finding(self) -> None:
        text = "applications:\n  web-app-demo:\n    services:\n      fork: {}\n"
        self.assertEqual([], forks_in(text))


if __name__ == "__main__":
    unittest.main()
