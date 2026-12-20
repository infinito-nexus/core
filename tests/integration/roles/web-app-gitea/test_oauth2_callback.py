from __future__ import annotations

import importlib
import re
import shutil
import subprocess
import unittest

from utils.cache.files import read_text

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-gitea.test_oauth2_callback"
)
LEGACY_SOURCE_NAME = _unit.LEGACY_SOURCE_NAME
ROLE_DIR = _unit.ROLE_DIR
source_name = _unit.source_name

AWK_LOOKUP = re.compile(r"awk -F '(?P<sep>[^']+)' '(?P<program>[^']+)'")


def setup_lookup() -> tuple[str, str]:
    task = read_text(str(ROLE_DIR / "tasks" / "setup" / "oidc.yml"))
    match = AWK_LOOKUP.search(task)
    if match is None:
        raise AssertionError("tasks/setup/oidc.yml looks the source up without awk")
    return match["sep"], match["program"]


def converge(listing: str, name: str) -> list[str]:
    """Run the setup's source lookup on ``listing`` and apply its add or update.

    Args:
        listing: what ``gitea admin auth list`` prints.
        name: the name the setup gives the source.

    Returns:
        The names of the OAuth2 sources after the setup ran.
    """
    sep, program = setup_lookup()
    found = subprocess.run(
        [shutil.which("awk"), "-F", sep, program],
        input=listing,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    rows = [re.split(r"\t+", line) for line in listing.splitlines()[1:]]
    sources = {row[0]: row[1] for row in rows if row[2] == "OAuth2"}
    if found:
        sources[found] = name
    else:
        sources[str(len(rows) + 1)] = name
    return list(sources.values())


class TestGiteaAuthSourceConvergence(unittest.TestCase):
    LISTING = (
        "ID\tName\t\t\tType\t\t\tEnabled\n"
        "1\tLDAP (example.org)\tLDAP (via BindDN)\ttrue\n"
        f"2\t{LEGACY_SOURCE_NAME}\tOAuth2\t\t\ttrue\n"
    )

    def test_the_legacy_source_is_renamed_not_duplicated(self) -> None:
        self.assertEqual(converge(self.LISTING, source_name()), [source_name()])

    def test_a_fresh_instance_gets_one_source(self) -> None:
        listing = (
            "ID\tName\tType\tEnabled\n1\tLDAP (example.org)\tLDAP (via BindDN)\ttrue\n"
        )
        self.assertEqual(converge(listing, source_name()), [source_name()])

    def test_a_converged_instance_stays_at_one_source(self) -> None:
        listing = f"ID\tName\tType\tEnabled\n2\t{source_name()}\tOAuth2\ttrue\n"
        self.assertEqual(converge(listing, source_name()), [source_name()])


if __name__ == "__main__":
    unittest.main()
