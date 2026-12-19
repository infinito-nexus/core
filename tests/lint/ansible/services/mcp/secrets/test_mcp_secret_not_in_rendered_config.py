from __future__ import annotations

import re
import unittest
from pathlib import Path

from utils.annotations.suppress import is_suppressed_at
from utils.cache.files import iter_project_files_with_content
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT

_RULE = "mcp-secret-not-in-rendered-config"

_MCP_SECRET = re.compile(
    r"lookup\(\s*['\"]mcp_credential['\"]"
    r"|secrets\.credentials\.mcp_"
    r"|mcp\.credential\b(?!\.owner\b)"
    r"|key_credential",
)
_VAR_DEFINITION = re.compile(r"^([A-Z][A-Z0-9_]*):\s*(.*)$")


def _role_files(suffix: str) -> list[tuple[Path, str]]:
    roles = PROJECT_ROOT / "roles"
    return [
        (Path(path), content)
        for path, content in iter_project_files_with_content(
            extensions=(suffix,), exclude_tests=True
        )
        if Path(path).is_relative_to(roles)
    ]


def _definitions() -> dict[str, str]:
    found: dict[str, str] = {}
    for path, content in _role_files(".yml"):
        if path.parent.name != "vars" or path.name != "main.yml":
            continue
        for line in content.splitlines():
            match = _VAR_DEFINITION.match(line)
            if match:
                found[match.group(1)] = match.group(2)
    return found


def credential_variables(definitions: dict[str, str]) -> set[str]:
    """Args:
        definitions: role variable name -> its raw definition.

    Returns:
        Every name whose definition references an MCP credential, directly or
        through another name in the set.
    """
    names = {name for name, value in definitions.items() if _MCP_SECRET.search(value)}
    while True:
        grown = {
            name
            for name, value in definitions.items()
            if name not in names
            and any(re.search(rf"\b{known}\b", value) for known in names)
        }
        if not grown:
            return names
        names |= grown


def is_secret_bearing(path: Path) -> bool:
    """Args:
        path: a role template.

    Returns:
        Whether the file exists to carry credentials.
    """
    return (
        path.name == "env.j2"
        or path.name.endswith(".env.j2")
        or path.parent.name == "env"
    )


def findings(templates: list[tuple[Path, str]], names: set[str]) -> list[str]:
    """Args:
        templates: (path, content) of every role template.
        names: the credential variables.

    Returns:
        ``path:line: text`` for every non-secret template line that renders a
        credential and carries no suppression.
    """
    use = re.compile(r"\b(" + "|".join(sorted(names)) + r")\b") if names else None
    found: list[str] = []
    for path, content in templates:
        if "templates" not in path.parts or is_secret_bearing(path):
            continue
        lines = content.splitlines()
        for idx, line in enumerate(lines):
            if not (_MCP_SECRET.search(line) or (use and use.search(line))):
                continue
            if is_suppressed_at(lines, idx + 1, _RULE, mode="same-or-above"):
                continue
            rel = path.relative_to(PROJECT_ROOT).as_posix()
            found.append(f"{rel}:{idx + 1}: {line.strip()}")
    return sorted(found)


class TestMcpSecretNotInRenderedConfig(unittest.TestCase):
    def test_no_non_secret_template_renders_an_mcp_credential(self) -> None:
        found = findings(_role_files(".j2"), credential_variables(_definitions()))
        self.assertEqual(
            [],
            found,
            f"MCP credential(s) rendered into non-secret files ({len(found)}); "
            f"move them into an env template or the adapter's mcp_adapter_env:\n"
            + "\n".join(f"  - {f}" for f in found),
        )

    def test_a_credential_variable_in_a_compose_template_is_found(self) -> None:
        names = credential_variables(
            {
                "APP_MCP_BEARER": "{{ lookup('config', application_id, 'secrets.credentials.mcp_bearer') }}",
                "APP_ADAPTER_BEARER": "{{ APP_MCP_BEARER }}",
            }
        )
        compose = PROJECT_ROOT / "roles/app" / ROLE_FILE_TEMPL_COMPOSE
        compose_line = "ADAPTER_BEARER: {{ APP_ADAPTER_BEARER | to_json }}"
        env = PROJECT_ROOT / "roles/app/templates/env/app.j2"
        found = findings(
            [
                (compose, f"      {compose_line}"),
                (env, "ADAPTER_BEARER={{ APP_ADAPTER_BEARER }}"),
            ],
            names,
        )
        self.assertEqual(
            [f"roles/app/{ROLE_FILE_TEMPL_COMPOSE}:1: {compose_line}"],
            found,
        )

    def test_the_credential_owner_is_no_credential(self) -> None:
        names = credential_variables(
            {
                "APP_MCP_USERNAME": "{{ lookup('users', lookup('config', application_id, 'mcp.credential.owner')).username }}",
            }
        )
        self.assertEqual(set(), names)


if __name__ == "__main__":
    unittest.main()
