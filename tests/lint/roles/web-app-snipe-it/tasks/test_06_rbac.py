from __future__ import annotations

import importlib
import itertools
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-snipe-it.tasks.test_06_rbac"
)
ROLE = _unit.ROLE
WEB_USER = _unit.WEB_USER
DOCKERFILE = ROLE / "files/Dockerfile"
COMPOSE = ROLE / ROLE_FILE_TEMPL_COMPOSE


def _instructions(dockerfile: str) -> list[tuple[str, list[str]]]:
    """
    Args:
        dockerfile: the text of a Dockerfile.

    Returns:
        ``(KEYWORD, arguments)`` per instruction line, comments left out.
    """
    return [
        (parts[0].upper(), parts[1:])
        for parts in (line.split() for line in dockerfile.splitlines())
        if parts and not parts[0].startswith("#")
    ]


def _build_args(compose: str) -> dict[str, str]:
    """
    Args:
        compose: the text of the role's compose template.

    Returns:
        The ``args:`` mapping of its build section, parsed as YAML.
    """
    lines = compose.splitlines()
    start = next(i for i, line in enumerate(lines) if line.strip() == "args:") + 1
    indent = len(lines[start]) - len(lines[start].lstrip())
    block = itertools.takewhile(
        lambda line: line.startswith(" " * indent), lines[start:]
    )
    return load_yaml_str("\n".join(line.strip() for line in block))


class TestWebUser(unittest.TestCase):
    def test_the_web_user_is_the_user_the_image_builds_the_code_as(self) -> None:
        instructions = _instructions(read_text(str(DOCKERFILE)))
        build_arg = f"${{{WEB_USER}}}"
        self.assertIn(("ARG", [WEB_USER]), instructions)
        self.assertEqual(
            [[build_arg]],
            [args for key, args in instructions if key == "USER" and args != ["root"]],
        )
        self.assertEqual(
            [f"--chown={build_arg}:{build_arg}"],
            [
                arg
                for key, args in instructions
                if key == "COPY"
                for arg in args
                if arg.startswith("--chown=")
            ],
        )
        self.assertEqual(
            f"{{{{ {WEB_USER} }}}}", _build_args(read_text(str(COMPOSE)))[WEB_USER]
        )


if __name__ == "__main__":
    unittest.main()
