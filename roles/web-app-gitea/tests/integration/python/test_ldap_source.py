from __future__ import annotations

import importlib
import re
import shutil
import subprocess
import unittest

from ansible.errors import AnsibleFilterError

from utils.cache.files import read_text

_unit = importlib.import_module(
    "roles.web-app-gitea.tests.unit.python.test_ldap_source"
)
CLEANUP_TASKS = _unit.CLEANUP_TASKS
SETUP_TASKS = _unit.SETUP_TASKS
gitea_ldap_source_plan = _unit.gitea_ldap_source_plan
role_vars = _unit.role_vars

AWK_LOOKUP = re.compile(
    r"awk -F '(?P<sep>[^']+)' -v (?P<var>\w+)=\{\{ GITEA_LDAP_SOURCE_TYPE \| quote \}\} "
    r"'(?P<program>[^']+)'"
)
HEADER = "ID\tName\t\t\t\tType\t\t\tEnabled\n"
OAUTH2_ROW = "4\tSSO Login (INFINITO.NEXUS)\tOAuth2\t\t\ttrue\n"
PRODUCTION_LISTING = (
    HEADER
    + "3\tLDAP (infinito.nexus)\t\tLDAP (via BindDN)\ttrue\n"
    + "1\tLDAP (Infinito.Nexus)\t\tLDAP (via BindDN)\ttrue\n"
    + OAUTH2_ROW
)
LOOKALIKE_LISTING = (
    HEADER
    + "2\tLDAP (example.org)\t\tLDAP (simple auth)\ttrue\n"
    + "5\tLDAP (via BindDN)\t\tOAuth2\t\t\ttrue\n"
)


def awk_lookup(task_path) -> re.Match[str]:
    match = AWK_LOOKUP.search(read_text(str(task_path)))
    if match is None:
        raise AssertionError(
            f"{task_path} looks the LDAP source up without awk by type"
        )
    return match


def run_awk(listing: str, *args: str) -> list[str]:
    return subprocess.run(
        [shutil.which("awk"), *args],
        input=listing,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()


def lookup(task_path, listing: str) -> list[str]:
    """Run the awk lookup of ``task_path`` on ``listing``.

    Args:
        task_path: the task file that carries the lookup.
        listing: what ``gitea admin auth list`` prints.

    Returns:
        The IDs the lookup prints.
    """
    match = awk_lookup(task_path)
    source_type = role_vars()["GITEA_LDAP_SOURCE_TYPE"]
    return run_awk(
        listing,
        "-F",
        match["sep"],
        "-v",
        f"{match['var']}={source_type}",
        match["program"],
    )


def converge(listing: str, linked: dict[str, int]) -> dict[str, str]:
    """Apply the setup's lookup, plan, delete and add or update to ``listing``.

    Args:
        listing: what ``gitea admin auth list`` prints.
        linked: users linked to each source ID of ``listing``.

    Returns:
        The LDAP sources after the setup ran, by ID.
    """
    source_type = role_vars()["GITEA_LDAP_SOURCE_TYPE"]
    name = role_vars()["GITEA_LDAP_SOURCE_NAME"]
    rows = [re.split(r"\t+", line) for line in listing.splitlines()[1:]]
    ids = lookup(SETUP_TASKS, listing)
    user_rows = [[row[0], str(linked[row[0]])] for row in rows] if len(ids) > 1 else []
    plan = gitea_ldap_source_plan(ids, user_rows)
    sources = {row[0]: row[1] for row in rows if row[2] == source_type}
    for source_id in plan["delete"]:
        if linked[source_id]:
            raise AssertionError(f"Gitea refuses to delete source {source_id} in use")
        del sources[source_id]
    if plan["keep"]:
        sources[plan["keep"]] = name
    else:
        sources[str(max([0, *(int(row[0]) for row in rows)]) + 1)] = name
    return sources


class TestLdapSourceLookup(unittest.TestCase):
    def test_one_source_is_found(self) -> None:
        listing = HEADER + "1\tLDAP\t\tLDAP (via BindDN)\ttrue\n" + OAUTH2_ROW
        self.assertEqual(lookup(SETUP_TASKS, listing), ["1"])

    def test_both_duplicates_are_found(self) -> None:
        self.assertEqual(lookup(SETUP_TASKS, PRODUCTION_LISTING), ["3", "1"])

    def test_no_source_yields_no_id(self) -> None:
        self.assertEqual(lookup(SETUP_TASKS, HEADER + OAUTH2_ROW), [])
        self.assertEqual(lookup(SETUP_TASKS, HEADER), [])

    def test_simple_auth_and_a_lookalike_name_are_not_the_role_source(self) -> None:
        self.assertEqual(lookup(SETUP_TASKS, LOOKALIKE_LISTING), [])

    def test_cleanup_finds_the_sources_by_type(self) -> None:
        self.assertEqual(lookup(CLEANUP_TASKS, PRODUCTION_LISTING), ["3", "1"])
        self.assertEqual(lookup(CLEANUP_TASKS, LOOKALIKE_LISTING), [])
        self.assertEqual(
            awk_lookup(CLEANUP_TASKS).groupdict(), awk_lookup(SETUP_TASKS).groupdict()
        )

    def test_the_former_name_lookups_miss_the_duplicate(self) -> None:
        self.assertEqual(
            [
                line.partition("\t")[0]
                for line in PRODUCTION_LISTING.splitlines()[1:]
                if "LDAP (infinito.nexus)" in line
            ],
            ["3"],
        )
        self.assertEqual(
            run_awk(
                PRODUCTION_LISTING,
                "-v",
                "name=LDAP (Infinito.Nexus)",
                "$0 ~ name {print $1; exit}",
            ),
            [],
        )


class TestLdapSourceConvergence(unittest.TestCase):
    def test_duplicates_with_users_on_one_converge_to_that_source(self) -> None:
        self.assertEqual(
            converge(PRODUCTION_LISTING, {"1": 12, "3": 0, "4": 3}),
            {"1": role_vars()["GITEA_LDAP_SOURCE_NAME"]},
        )

    def test_duplicates_without_users_converge_to_the_lowest_id(self) -> None:
        self.assertEqual(
            converge(PRODUCTION_LISTING, {"1": 0, "3": 0, "4": 0}),
            {"1": role_vars()["GITEA_LDAP_SOURCE_NAME"]},
        )

    def test_duplicates_with_users_on_both_are_left_alone(self) -> None:
        with self.assertRaises(AnsibleFilterError):
            converge(PRODUCTION_LISTING, {"1": 12, "3": 2, "4": 3})

    def test_a_fresh_instance_gets_one_source(self) -> None:
        self.assertEqual(
            converge(HEADER + OAUTH2_ROW, {"4": 0}),
            {"5": role_vars()["GITEA_LDAP_SOURCE_NAME"]},
        )

    def test_a_converged_instance_stays_at_one_source(self) -> None:
        name = role_vars()["GITEA_LDAP_SOURCE_NAME"]
        listing = HEADER + f"1\t{name}\t\tLDAP (via BindDN)\ttrue\n" + OAUTH2_ROW
        self.assertEqual(converge(listing, {"1": 12, "4": 3}), {"1": name})


if __name__ == "__main__":
    unittest.main()
