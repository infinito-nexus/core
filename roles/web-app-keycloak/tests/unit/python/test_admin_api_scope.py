from __future__ import annotations

import json
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any

from .templates.test_realm_import_json import ROLE_DIR, ROLE_VARS
from .test_usage_client_tasks import ENV, KCADM, REALM, argv, evaluate, holds

SCOPE = ROLE_VARS["KEYCLOAK_ADMIN_API_SCOPE"]
UTIL = ROLE_DIR / "tasks/utils/admin_api_scope.yml"
SCOPE_ID = "s-admin"
CLIENT = {"id": "c1", "clientId": "opentalk-controller"}
OTHER = {"id": "c2", "clientId": "other"}
NOISE = "Logging into http://127.0.0.1:8080 as user admin of realm master\n"


def role_var(name: str, **context):
    """
    Args:
        name: a variable of ``vars/main.yml``.
        context: the variables its expression reads.

    Returns:
        The variable's value, with Ansible's ``contains`` test.
    """
    env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    env.tests["contains"] = lambda seq, value: value in seq
    bare = ROLE_VARS[name].strip().removeprefix("{{").removesuffix("}}")
    return env.compile_expression(bare)(**context)


def scopes_stdout(*names: str) -> dict:
    """
    Args:
        names: client scope names the realm holds.

    Returns:
        A registered kcadm read of those client scopes.
    """
    scopes = [
        {"id": SCOPE_ID if name == SCOPE else f"s-{name}", "name": name}
        for name in names
    ]
    return {"stdout": NOISE + json.dumps(scopes)}


class TestAdminApiScopeRoutine(unittest.TestCase):
    def setUp(self) -> None:
        (
            self.read_scopes,
            self.refuse_scope,
            self.guarded,
        ) = load_yaml_any(str(UTIL))
        self.read_clients, self.assign = self.guarded["block"]
        self.refuse_clients, self.read_held, self.put = self.assign["block"]
        self.context = {
            "keycloak_admin_api_kcadm": KCADM,
            "keycloak_admin_api_realm": REALM,
            "keycloak_admin_api_clients": [CLIENT["clientId"]],
            "KEYCLOAK_ADMIN_API_SCOPE": SCOPE,
        }

    def with_vars(self, task: dict, **context) -> dict:
        """
        Args:
            task: a task or block of the routine.
            context: the variables its vars read.

        Returns:
            ``context`` extended by the task's own vars, resolved.
        """
        resolved = dict(context)
        for name, expression in (task.get("vars") or {}).items():
            resolved[name] = evaluate(expression, **resolved)
        return resolved

    def plan(self, clients: list[dict], held: list[str]) -> dict:
        """
        Args:
            clients: the clients the realm holds.
            held: ids of the default client scopes the wanted client holds.

        Returns:
            The context the assignment block runs with, one held result included.
        """
        context = self.with_vars(
            self.assign,
            **self.context,
            keycloak_admin_api_scope_list=scopes_stdout("basic", "roles", SCOPE),
            keycloak_admin_api_client_list={"stdout": NOISE + json.dumps(clients)},
        )
        found = evaluate(self.read_held["loop"], **context)
        context["held_result"] = {
            "item": found[0] if found else None,
            "stdout": NOISE + json.dumps([{"id": i, "name": i} for i in held]),
        }
        return context

    def test_the_scope_read_lists_the_client_scopes_of_the_realm(self) -> None:
        self.assertEqual(
            argv(self.read_scopes["ansible.builtin.shell"], **self.context),
            [
                KCADM,
                "get",
                "client-scopes",
                "-r",
                REALM,
                "--fields",
                "id,name",
                "--format",
                "json",
            ],
        )
        self.assertIs(self.read_scopes["changed_when"], False)

    def test_a_realm_without_the_scope_is_refused_with_the_version(self) -> None:
        for names, accepted in ((("basic", "roles"), False), (("basic", SCOPE), True)):
            with self.subTest(names=names):
                context = self.with_vars(
                    self.refuse_scope,
                    **self.context,
                    keycloak_admin_api_scope_list=scopes_stdout(*names),
                )
                that = self.refuse_scope["ansible.builtin.assert"]["that"]
                self.assertIs(holds(that, **context), accepted)
        message = ENV.from_string(
            self.refuse_scope["ansible.builtin.assert"]["fail_msg"]
        ).render(**self.context)
        self.assertIn("26.8.2", message)
        self.assertIn(SCOPE, message)

    def test_an_empty_client_list_only_checks_the_scope(self) -> None:
        for clients, runs in (([], False), ([CLIENT["clientId"]], True)):
            with self.subTest(clients=clients):
                context = {**self.context, "keycloak_admin_api_clients": clients}
                self.assertIs(holds(self.guarded["when"], **context), runs)
        self.assertNotIn("when", self.read_clients)
        self.assertNotIn("when", self.assign)
        self.assertNotIn("when", self.refuse_scope)
        self.assertNotIn("when", self.read_scopes)

    def test_the_client_read_lists_the_clients_of_the_realm(self) -> None:
        self.assertEqual(
            argv(self.read_clients["ansible.builtin.shell"], **self.context),
            [
                KCADM,
                "get",
                "clients",
                "-r",
                REALM,
                "--fields",
                "id,clientId",
                "--format",
                "json",
            ],
        )
        self.assertIs(self.read_clients["changed_when"], False)

    def test_a_client_the_realm_lacks_is_refused(self) -> None:
        for clients, accepted in (([OTHER], False), ([OTHER, CLIENT], True)):
            with self.subTest(clients=clients):
                context = self.with_vars(self.refuse_clients, **self.plan(clients, []))
                that = self.refuse_clients["ansible.builtin.assert"]["that"]
                self.assertIs(holds(that, **context), accepted)

    def test_only_the_wanted_client_has_its_scopes_read(self) -> None:
        context = self.plan([OTHER, CLIENT], [])
        self.assertEqual(evaluate(self.read_held["loop"], **context), [CLIENT])
        self.assertEqual(
            argv(self.read_held["ansible.builtin.shell"], **context, item=CLIENT),
            [
                KCADM,
                "get",
                "clients/c1/default-client-scopes",
                "-r",
                REALM,
                "--format",
                "json",
            ],
        )
        self.assertIs(self.read_held["changed_when"], False)

    def test_a_client_lacking_the_scope_gets_exactly_one_put(self) -> None:
        context = self.plan([OTHER, CLIENT], ["s-basic", "s-roles"])
        item = context["held_result"]
        self.assertTrue(holds(self.put["when"], **context, item=item))
        self.assertEqual(
            argv(self.put["ansible.builtin.shell"], **context, item=item),
            [
                KCADM,
                "update",
                f"clients/c1/default-client-scopes/{SCOPE_ID}",
                "-r",
                REALM,
            ],
        )
        self.assertEqual(
            evaluate(self.put["loop"], keycloak_admin_api_held={"results": [item]}),
            [item],
        )

    def test_a_client_holding_the_scope_gets_no_put(self) -> None:
        context = self.plan([OTHER, CLIENT], ["s-basic", SCOPE_ID])
        self.assertFalse(
            holds(self.put["when"], **context, item=context["held_result"])
        )


if __name__ == "__main__":
    unittest.main()
