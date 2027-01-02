from __future__ import annotations

import json
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any

from .test_usage_client_tasks import (
    KCADM,
    REALM,
    ROLE_DIR,
    ROLE_VARS,
    VIEW_USERS,
    argv,
    evaluate,
    holds,
)

IMPORT = ROLE_DIR / "templates/import"
UTILS = ROLE_DIR / "tasks/utils"
ORDER = {
    "client_id": "sync-lists",
    "name": 'Sync with "lists"',
    "description": "Reads who came and who left",
    "secret": "s3cret",
    "roles": [VIEW_USERS],
}
ACCOUNT = "service-account-sync-lists"


def client() -> dict:
    """
    Returns:
        The client the order asks for, as the module hands it to Keycloak.
    """
    env = Environment(
        loader=FileSystemLoader(IMPORT),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["to_json"] = json.dumps
    template = env.get_template("integration.json.j2")
    return json.loads(template.render(keycloak_integration=ORDER))


class TestIntegrationClient(unittest.TestCase):
    def test_the_client_signs_in_as_itself_and_nobody_through_it(self) -> None:
        made = client()
        self.assertEqual(
            {name: made[name] for name in ("clientId", "name", "secret")},
            {
                "clientId": ORDER["client_id"],
                "name": ORDER["name"],
                "secret": ORDER["secret"],
            },
        )
        self.assertTrue(made["serviceAccountsEnabled"])
        for flow in (
            "publicClient",
            "standardFlowEnabled",
            "implicitFlowEnabled",
            "directAccessGrantsEnabled",
        ):
            with self.subTest(flow=flow):
                self.assertFalse(made[flow])


class TestIntegrationTasks(unittest.TestCase):
    def setUp(self) -> None:
        (
            self.upsert,
            self.read,
            self.converge,
            self.scope,
        ) = load_yaml_any(str(UTILS / "integration/client.yml"))
        self.grant, self.revoke = self.converge["block"]
        self.context = {
            "KEYCLOAK_EXEC_KCADM": KCADM,
            "KEYCLOAK_REALM": REALM,
            "KEYCLOAK_CONSOLE_ROLE_CLIENT": ROLE_VARS["KEYCLOAK_CONSOLE_ROLE_CLIENT"],
            "keycloak_integration": ORDER,
            "keycloak_integration_account": ACCOUNT,
        }

    def plan(self, held: list[str]) -> dict:
        """
        Args:
            held: realm-management roles the live service account holds.

        Returns:
            The context with the block vars resolved for that account.
        """
        stdout = "Logging into the server\n" + json.dumps(
            [{"name": name} for name in held]
        )
        context = {**self.context, "keycloak_integration_roles": {"stdout": stdout}}
        for name, expression in self.converge["vars"].items():
            context[name] = evaluate(expression, **context)
        return context

    def test_the_roles_are_those_of_the_account_of_the_client(self) -> None:
        (task,) = load_yaml_any(str(UTILS / "integration.yml"))
        (account,) = task["block"][1]["vars"].values()
        self.assertEqual(argv(account, **self.context), [ACCOUNT])

    def test_a_fresh_account_gets_its_roles_and_loses_none(self) -> None:
        context = self.plan([])
        self.assertTrue(holds(self.grant["when"], **context))
        self.assertFalse(holds(self.revoke["when"], **context))
        self.assertEqual(
            argv(self.grant["ansible.builtin.shell"], **context),
            [
                KCADM,
                "add-roles",
                "-r",
                REALM,
                "--uusername",
                ACCOUNT,
                "--cclientid",
                "realm-management",
                "--rolename",
                VIEW_USERS,
            ],
        )

    def test_a_second_deploy_changes_nothing(self) -> None:
        context = self.plan([VIEW_USERS])
        self.assertFalse(holds(self.grant["when"], **context))
        self.assertFalse(holds(self.revoke["when"], **context))
        for exists in (False, True):
            with self.subTest(exists=exists):
                changed = evaluate(
                    self.upsert["changed_when"],
                    keycloak_integration_client={"object_exists": exists},
                )
                self.assertIs(changed, not exists)

    def test_an_account_that_could_change_people_loses_that(self) -> None:
        context = self.plan(["manage-users", VIEW_USERS])
        self.assertFalse(holds(self.grant["when"], **context))
        self.assertTrue(holds(self.revoke["when"], **context))
        self.assertEqual(
            argv(self.revoke["ansible.builtin.shell"], **context)[1:],
            [
                "remove-roles",
                "-r",
                REALM,
                "--uusername",
                ACCOUNT,
                "--cclientid",
                "realm-management",
                "--rolename",
                "manage-users",
            ],
        )


if __name__ == "__main__":
    unittest.main()
