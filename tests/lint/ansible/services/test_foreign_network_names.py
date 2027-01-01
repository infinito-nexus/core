"""Lint: no role names the network of another role by hand.

Who joins whose network follows from ``meta/networks.yml`` and
``meta/services.yml`` through the ``compose_networks`` and
``container_networks`` lookups. A connection written into a template is missing
there, so kubernetes mode has no NetworkPolicy for it and refuses the role.

Three forms are findings:

* an external network in a ``*.yml.j2``. The host network of swarm,
  ``name: host``, belongs to no role and is allowed, and so is an external
  volume, secret or config.
* the name of another role's network: built from the id of that role in a
  variable or a template line about a network, or written out behind
  ``--network``. ``lookup('provider_network', '<service>')`` returns the name
  instead.
* a kubernetes mark of :mod:`utils.networks.kubernetes`. Only the lookups set
  one, so a role cannot name its own readers.
"""

from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.networks.kubernetes import CONSUMERS, PROVIDER, READER
from utils.roles.entity.name import entity_name
from utils.roles.mapping import (
    ROLE_FILE_DEFAULTS_MAIN,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

from . import PROJECT_ROOT

EXTERNAL_RE = re.compile(
    r"\bexternal[\"']?\s*:\s*(?:\{\{\s*)?[\"']?(?:true|yes)\b", re.IGNORECASE
)
HOST_RE = re.compile(r"\bname[\"']?\s*:\s*[\"']?host\b")
SECTION_RE = re.compile(r"^(?:\{\{\s*lookup\(\s*['\"]compose_)?([a-z]+)\b")
NO_NETWORK = frozenset({"volumes", "secrets", "configs"})
MARK_RE = re.compile(rf"\b(?:{CONSUMERS}|{PROVIDER}|{READER})\b")
OPTION_RE = re.compile(r"--network[= ]['\"]?(?:\{\{\s*)?(\w[\w-]*)")
QUOTED_RE = re.compile(r"[\"']([a-z0-9]+(?:-[a-z0-9]*)+)[\"']")
VARIABLES = (ROLE_FILE_VARS_MAIN, ROLE_FILE_DEFAULTS_MAIN)


def external_networks(role: Path) -> list[str]:
    """
    Args:
        role: the directory of a role.

    Returns:
        One finding per hand-written external network in its templates.
    """
    findings = []
    for path in sorted(role.glob("templates/**/*.yml.j2")):
        lines = read_text(str(path)).splitlines()
        section = ""
        for number, line in enumerate(lines, start=1):
            opened = SECTION_RE.match(line)
            section = opened[1] if opened else section
            if section in NO_NETWORK or not EXTERNAL_RE.search(line):
                continue
            if not any(map(HOST_RE.search, lines[max(number - 2, 0) : number + 1])):
                findings.append(
                    f"{role.name}/{path.relative_to(role)}:{number}: an external "
                    "network is written by hand"
                )
    return findings


def _variables(role: Path) -> dict[str, tuple[str, str]]:
    """
    Args:
        role: the directory of a role.

    Returns:
        ``{name: (file, value)}`` of the text variables the role sets.
    """
    found = {}
    for name in VARIABLES:
        loaded = load_yaml_any(str(role / name), default_if_missing={})
        for key, value in (loaded if isinstance(loaded, dict) else {}).items():
            if isinstance(value, str):
                found[str(key)] = (name, value)
    return found


def foreign_names(role: Path, networks: dict[str, str]) -> list[str]:
    """
    Args:
        role: the directory of a role.
        networks: the name of the network of every role.

    Returns:
        One finding per network of another role it names, and per mark it sets.
    """
    others = networks.keys() - {role.name}
    names = {networks[other] for other in others} - {networks[role.name]}
    variables = _variables(role)
    aliases = {key for key, (_, value) in variables.items() if value.strip() in others}

    def foreign(text: str) -> bool:
        if "entity_name" not in text:
            return False
        if aliases & set(re.findall(r"\w+", text)):
            return True
        return any(
            other == literal or (literal.endswith("-") and other.startswith(literal))
            for literal in QUOTED_RE.findall(text)
            for other in others
        )

    def attaches(text: str) -> bool:
        return any(
            variables.get(name, ("", name))[1].strip() in names
            for name in OPTION_RE.findall(text)
        )

    findings = [
        f"{role.name}/{name}: {key} names the network of another role"
        for key, (name, value) in variables.items()
        if ("NETWORK" in key.upper() and foreign(value)) or attaches(value)
    ]
    for path in sorted(role.glob("templates/**/*.j2")):
        for number, line in enumerate(read_text(str(path)).splitlines(), start=1):
            where = f"{role.name}/{path.relative_to(role)}:{number}"
            if ("network" in line.lower() and foreign(line)) or attaches(line):
                findings.append(f"{where}: names the network of another role")
            if MARK_RE.search(line):
                findings.append(f"{where}: sets a mark only the lookups may set")
    return findings


def findings(roles_dir: Path) -> list[str]:
    """
    Args:
        roles_dir: the directory that holds the roles.

    Returns:
        Every finding over all roles.
    """
    roles = [path for path in sorted(roles_dir.iterdir()) if path.is_dir()]
    networks = {path.name: entity_name(path.name) for path in roles}
    return [
        finding
        for role in roles
        for finding in (*external_networks(role), *foreign_names(role, networks))
    ]


class TestForeignNetworkNames(unittest.TestCase):
    def test_no_role_names_the_network_of_another_role(self) -> None:
        found = findings(PROJECT_ROOT / "roles")
        self.assertEqual(
            [],
            found,
            "declare the connection in meta/networks.yml and meta/services.yml, and "
            "take a name from lookup('provider_network', '<service>'):\n"
            + "\n".join(found),
        )


class TestTheRuleItself(unittest.TestCase):
    def check(self, path: str, content: str) -> list[str]:
        """Args:
            path: the file to write below the role ``web-app-a``.
            content: its text.

        Returns:
            The findings, beside a second role ``svc-db-b``.
        """
        with tempfile.TemporaryDirectory() as scratch:
            roles = Path(scratch)
            (roles / "svc-db-b").mkdir()
            file = roles / "web-app-a" / path
            file.parent.mkdir(parents=True)
            file.write_text(content)
            return findings(roles)

    def test_an_external_network_is_found_in_every_notation(self) -> None:
        for content in (
            "  b:\n    external: true\n",
            "networks:\n  b: {external: true}\n",
            "networks:\n  b:\n    external: {{ true }}\n",
            "volumes:\n{{ lookup('compose_networks') }}\n  b:\n    external: true\n",
        ):
            with self.subTest(content):
                self.assertEqual(1, len(self.check(ROLE_FILE_TEMPL_COMPOSE, content)))

    def test_a_name_written_by_hand_is_found(self) -> None:
        for path, content in (
            (ROLE_FILE_VARS_MAIN, "A_NETWORK: \"{{ 'svc-db-b' | entity_name }}\"\n"),
            (
                ROLE_FILE_DEFAULTS_MAIN,
                "A_NETWORK: \"{{ ('svc-db-' ~ X) | entity_name }}\"\n",
            ),
            (
                ROLE_FILE_VARS_MAIN,
                'A_NETWORK: b\nA_ARGUMENTS: "--network={{ A_NETWORK }}"\n',
            ),
            (ROLE_FILE_VARS_MAIN, "A_ARGUMENTS: --rm --network b\n"),
            ("templates/run.sh.j2", "--network={{ 'svc-db-b' | entity_name }}\n"),
            ("templates/run.sh.j2", "--network=b\n"),
        ):
            with self.subTest(content):
                self.assertEqual(1, len(self.check(path, content)))

    def test_a_name_behind_a_second_variable_is_found(self) -> None:
        content = 'A_ROLE: svc-db-b\nA_NETWORK: "{{ A_ROLE | entity_name }}"\n'
        self.assertEqual(1, len(self.check(ROLE_FILE_VARS_MAIN, content)))

    def test_a_mark_written_by_hand_is_found(self) -> None:
        for mark in (CONSUMERS, PROVIDER, READER):
            with self.subTest(mark):
                content = f"networks:\n  default:\n    {mark}: [svc-db-b]\n"
                self.assertEqual(1, len(self.check(ROLE_FILE_TEMPL_COMPOSE, content)))

    def test_what_belongs_to_no_other_role_is_allowed(self) -> None:
        for path, content in (
            (
                ROLE_FILE_TEMPL_COMPOSE,
                "networks:\n  h:\n    external: true\n    name: host\n",
            ),
            (
                ROLE_FILE_TEMPL_COMPOSE,
                "networks:\n  h:\n    name: host\n    external: true\n",
            ),
            (ROLE_FILE_TEMPL_COMPOSE, "volumes:\n  b:\n    external: true\n"),
            (
                ROLE_FILE_TEMPL_COMPOSE,
                "{{ lookup('compose_volumes') }}\n  b:\n    external: true\n",
            ),
            (ROLE_FILE_VARS_MAIN, "A_NETWORK: \"{{ 'web-app-a' | entity_name }}\"\n"),
            (ROLE_FILE_VARS_MAIN, "A_PRIVATE_NETWORK: b\n"),
            (
                ROLE_FILE_DEFAULTS_MAIN,
                "A_NETWORK: \"{{ lookup('provider_network', 'b') }}\"\n",
            ),
            ("templates/run.sh.j2", "HOST={{ 'svc-db-b' | entity_name }}\n"),
            ("templates/run.sh.j2", "--network=host\n"),
        ):
            with self.subTest(content):
                self.assertEqual([], self.check(path, content))


if __name__ == "__main__":
    unittest.main()
