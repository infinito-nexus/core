from __future__ import annotations

import unittest
from types import SimpleNamespace

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any, load_yaml_str

LINK = PROJECT_ROOT / "roles/web-app-odoo/tasks/05_oidc/keycloak_link.yml"
MODULE = "database_query"
ODOO = "web-app-odoo"
KEYCLOAK = "web-app-keycloak"
ADMIN = "platformadmin"
PROVIDER_ID = "4"
LINK_SQL = "files/sql/oidc/update/user-oauth-link.sql"
ODOO_ADMIN_ROW = [["2"]]

KEYCLOAK_GATED_LINK = """
- name: query keycloak
  database_query:
    config: "{{ lookup('database', 'web-app-keycloak') }}"
    query_file: "{{ role_path }}/files/sql/oidc/select/keycloak/realm-user.sql"
    named_args:
      admin: "{{ lookup('users', 'platform_administrator').username }}"
    expect_rows: true
  register: keycloak_users
- name: link
  database_query:
    config: "{{ lookup('database', application_id) }}"
    query_file: "{{ role_path }}/files/sql/oidc/update/user-oauth-link.sql"
    named_args:
      provider_id: "{{ keycloak_provider.rows[0][0] | int }}"
      oauth_uid: "{{ lookup('users', 'platform_administrator').username }}"
      login: "{{ lookup('users', 'platform_administrator').username }}"
  when: keycloak_users.rows | map('first') | select('equalto', lookup('users', 'platform_administrator').username) | list | length > 0
"""


def _lookup(name: str, *terms: object, **_options: object) -> object:
    if name == "users":
        return SimpleNamespace(username=ADMIN)
    if name == "database":
        return terms[0]
    raise KeyError(name)


def _environment() -> Environment:
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["bool"] = bool
    environment.globals["lookup"] = _lookup
    return environment


def _render(value: object, facts: dict) -> object:
    if isinstance(value, dict):
        return {key: _render(item, facts) for key, item in value.items()}
    if isinstance(value, str):
        return _environment().from_string(value).render(**facts)
    return value


def _holds(expression: object, facts: dict) -> bool:
    return bool(_environment().compile_expression(str(expression))(**facts))


def run(tasks: list[dict], odoo_logins: set[str]) -> SimpleNamespace:
    """Play the tasks against a Keycloak that has not imported the LDAP-federated administrator yet.

    Args:
        tasks: the ``database_query`` tasks, in play order.
        odoo_logins: the logins ``res_users`` holds.

    Returns:
        ``links`` (named_args of every executed link UPDATE), ``failures``
        (names of tasks whose ``failed_when`` holds) and ``databases`` (every
        database a task queried).
    """
    facts: dict = {
        "application_id": ODOO,
        "role_path": "/role",
        "MASK_CREDENTIALS_IN_LOGS": False,
        "keycloak_provider": {"rows": [[PROVIDER_ID]]},
    }
    result = SimpleNamespace(links=[], failures=[], databases=[])
    for task in tasks:
        if not _holds(task.get("when", True), facts):
            continue
        args = _render(task[MODULE], facts)
        result.databases.append(args["config"])
        rows: list = []
        if args["config"] == ODOO and args["query_file"].endswith(LINK_SQL):
            result.links.append(args["named_args"])
            rows = ODOO_ADMIN_ROW if args["named_args"]["login"] in odoo_logins else []
        if "register" in task:
            facts[task["register"]] = {"rows": rows}
        if "failed_when" in task and _holds(task["failed_when"], facts):
            result.failures.append(task["name"])
    return result


class TestAdministratorKeycloakLink(unittest.TestCase):
    def setUp(self) -> None:
        self.tasks = load_yaml_any(str(LINK))

    def test_the_administrator_is_linked_before_keycloak_imported_it(self) -> None:
        result = run(self.tasks, {ADMIN})

        self.assertEqual(
            result.links,
            [{"provider_id": PROVIDER_ID, "oauth_uid": ADMIN, "login": ADMIN}],
        )
        self.assertEqual(result.failures, [])

    def test_the_link_reads_no_keycloak_database(self) -> None:
        self.assertNotIn(KEYCLOAK, run(self.tasks, {ADMIN}).databases)

    def test_a_missing_odoo_administrator_fails_the_link(self) -> None:
        result = run(self.tasks, set())

        self.assertEqual(len(result.failures), 1)
        self.assertIn("Link administrator", result.failures[0])

    def test_the_keycloak_gated_link_skips_the_unimported_administrator(self) -> None:
        result = run(load_yaml_str(KEYCLOAK_GATED_LINK), {ADMIN})

        self.assertEqual(result.links, [])
        self.assertEqual(result.failures, [])


if __name__ == "__main__":
    unittest.main()
