from __future__ import annotations

import functools
import tempfile
import unittest
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from utils.cache.yaml import load_yaml_any
from utils.manager.value_generator import ValueGenerator
from utils.roles.mapping import ROLE_FILE_META_SECRETS, ROLE_FILE_META_USERS

from . import PROJECT_ROOT

SUPPLIED = "plain"


def named_algorithms(node: Any, path: str) -> Iterator[tuple[str, str]]:
    """
    Args:
        node: a branch of a role's credentials or users.
        path: the dotted name of that branch.

    Returns:
        The dotted name and the algorithm of every entry below it that names one.
    """
    if not isinstance(node, Mapping):
        return
    algorithm = node.get("algorithm")
    if isinstance(algorithm, str):
        yield path, algorithm
    for key, value in node.items():
        yield from named_algorithms(value, f"{path}.{key}")


@functools.cache
def is_known(algorithm: str) -> bool:
    if algorithm == SUPPLIED:
        return True
    try:
        ValueGenerator().generate_value(algorithm)
    except ValueError:
        return False
    return True


def offenders(roles_dir: Path) -> list[str]:
    """
    Args:
        roles_dir: the folder that holds one folder per role.

    Returns:
        One line per credential or user whose algorithm no generator has.
    """
    found = []
    for name in (ROLE_FILE_META_SECRETS, ROLE_FILE_META_USERS):
        for file in sorted(roles_dir.glob(f"*/{name}")):
            schema = load_yaml_any(str(file), default_if_missing=None)
            role = file.relative_to(roles_dir).parts[0]
            found.extend(
                f"{role}/{name}: {path.lstrip('.')} names {algorithm!r}"
                for path, algorithm in named_algorithms(schema, "")
                if not is_known(algorithm)
            )
    return found


class TestSecretAlgorithms(unittest.TestCase):
    def test_every_role_names_an_algorithm_the_generator_has(self) -> None:
        self.assertEqual(offenders(PROJECT_ROOT / "roles"), [])

    def test_control_an_unknown_algorithm_is_found_at_any_depth(self) -> None:
        with tempfile.TemporaryDirectory() as scratch:
            secrets = Path(scratch, "web-app-probe", ROLE_FILE_META_SECRETS)
            secrets.parent.mkdir(parents=True)
            secrets.write_text(
                "credentials:\n"
                "  outer:\n"
                "    inner: {algorithm: imaginary}\n"
                "  supplied: {algorithm: plain}\n",
                encoding="utf-8",
            )
            (only,) = offenders(Path(scratch))
        self.assertIn("web-app-probe", only)
        self.assertIn("credentials.outer.inner names 'imaginary'", only)


if __name__ == "__main__":
    unittest.main()
