# covers: roles/web-app-keycloak/** roles/web-app-keycloak/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import copy
import json
import re
import unittest

from ansible.errors import AnsibleFilterError
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from .test_backchannel_tls import render_env
from .test_realm_import_json import (
    PROJECT_ROOT,
    ROLE_SERVICES,
    ROLE_VARS,
    config_lookup,
    render,
    role_filters,
)

REALM = "example.com"
REALM_ID = "0f1e2d3c-0000-4000-8000-000000000001"
MASTER = "master"
MASTER_ID = "0f1e2d3c-0000-4000-8000-000000000002"
CONSOLE = "security-admin-console"
OPENTALK = "web-app-opentalk"
OPENTALK_SERVICES = load_yaml_any(
    str(PROJECT_ROOT / "roles" / OPENTALK / ROLE_FILE_META_SERVICES)
)
OPENTALK_CLIENT = OPENTALK_SERVICES["sso"]["oidc"]["frontend_client_id"]
FILTER_KEY = "QUARKUS_LOG_FILTER__ORG_KEYCLOAK_EVENTS__IF_STARTS_WITH"
RESOLVED = (
    "KEYCLOAK_EVENT_LOG_TYPES",
    "KEYCLOAK_EVENT_LOG_SIGN_IN_CLIENTS",
    "KEYCLOAK_EVENT_LOG_CLIENT_IDS",
    "KEYCLOAK_EVENT_LOG_SILENT_CLIENTS",
    "KEYCLOAK_EVENT_LOG_FILTER",
)


def event_log_variables(realm: dict, realm_id: str, **log: object) -> dict[str, object]:
    """
    Args:
        realm: the rendered realm dictionary.
        realm_id: value of ``KEYCLOAK_REALM_ID``.
        log: values replacing those below ``services.keycloak.events.log``.

    Returns:
        The event log variables of ``vars/main.yml``, resolved from
        ``meta/services.yml``.
    """
    services = copy.deepcopy(ROLE_SERVICES)
    services["keycloak"]["events"]["log"].update(log)
    config = config_lookup(services)

    def lookup(name, *terms):
        if name == "applications":
            return {OPENTALK: {"services": OPENTALK_SERVICES}}
        return config(name, *terms)

    env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    env.filters.update(role_filters("oidc_clients") | role_filters("event_log"))
    resolved: dict[str, object] = {
        "KEYCLOAK_EVENT_LOG_LEVEL": ROLE_VARS["KEYCLOAK_EVENT_LOG_LEVEL"],
        "KEYCLOAK_EVENT_TYPES": ROLE_VARS["KEYCLOAK_EVENT_TYPES"],
        "KEYCLOAK_REALM_ID": realm_id,
    }
    for name in RESOLVED:
        expression = ROLE_VARS[name].strip().removeprefix("{{").removesuffix("}}")
        resolved[name] = env.compile_expression(expression)(
            lookup=lookup,
            application_id="web-app-keycloak",
            KEYCLOAK_REALM=realm["realm"],
            KEYCLOAK_DICTIONARY_REALM=realm,
            **resolved,
        )
    return resolved


def dropped(message: str, value: str) -> bool:
    """
    Args:
        message: what Keycloak hands to the logger.
        value: the rendered value, a list with escaped commas.

    Returns:
        Whether Quarkus drops the message, by its reading of ``if-starts-with``.
    """
    prefixes = [
        prefix.replace("\\,", ",") for prefix in re.split(r"(?<!\\),", value) if prefix
    ]
    return message.startswith(tuple(prefixes))


def event(name: str, client: str, realm: str, realm_id: str) -> str:
    """
    Args:
        name: event type.
        client: client the event belongs to.
        realm: realm name.
        realm_id: realm id.

    Returns:
        A user event the way Keycloak's ``jboss-logging`` listener writes it.
    """
    return (
        f'type="{name}", realmId="{realm_id}", realmName="{realm}", '
        f'clientId="{client}", userId="u", ipAddress="203.0.113.5"'
    )


class TestEventLogFilter(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.realm = json.loads(
            render(["web-app-suitecrm"], client_apps=["web-app-stalwart"])
        )
        cls.clients = [client["clientId"] for client in cls.realm["clients"]]
        cls.known = ROLE_VARS["KEYCLOAK_EVENT_TYPES"]

    def value(self, realm_id: str, **log: object) -> str:
        """
        Args:
            realm_id: value of ``KEYCLOAK_REALM_ID``.
            log: values replacing those below ``services.keycloak.events.log``.

        Returns:
            The filter as the rendered env file hands it to Keycloak.
        """
        variables = event_log_variables(self.realm, realm_id, **log)
        return render_env(False, False, variables)[FILTER_KEY]

    def signed_in(self, value: str) -> list[str]:
        """
        Args:
            value: the rendered filter.

        Returns:
            The clients of the realm whose successful sign-ins are written.
        """
        return [
            client
            for client in self.clients
            if not dropped(event("LOGIN", client, REALM, REALM_ID), value)
        ]

    def test_of_all_sign_ins_to_the_realm_only_the_listed_are_written(self) -> None:
        self.assertGreater(len(self.clients), 8)
        for listed in ([CONSOLE], ["account-console", CONSOLE], []):
            with self.subTest(listed=listed):
                value = self.value(REALM_ID, sign_in_clients=listed)
                self.assertEqual(self.signed_in(value), listed)

    def test_a_client_an_application_creates_by_itself_is_silent_too(self) -> None:
        self.assertNotIn(OPENTALK_CLIENT, self.clients)
        message = event("LOGIN", OPENTALK_CLIENT, REALM, REALM_ID)
        self.assertTrue(dropped(message, self.value(REALM_ID)))

    def test_an_unknown_name_in_either_list_stops_the_deploy(self) -> None:
        for key, name in (("types", "REGISTRE"), ("sign_in_clients", "admin-consol")):
            with (
                self.subTest(key=key),
                self.assertRaisesRegex(AnsibleFilterError, f"{key} names {name};"),
            ):
                self.value(REALM_ID, **{key: [name]})

    def test_every_sign_in_to_the_master_realm_is_written(self) -> None:
        for client in (CONSOLE, "admin-cli"):
            with self.subTest(client=client):
                message = event("LOGIN", client, MASTER, MASTER_ID)
                self.assertFalse(dropped(message, self.value(REALM_ID)))

    def test_no_sign_in_is_written_while_the_realm_id_is_unknown(self) -> None:
        self.assertEqual(self.signed_in(self.value("")), [])

    def test_a_successful_event_is_written_only_when_the_list_names_it(self) -> None:
        value = self.value(REALM_ID, types=["REGISTER", "IMPERSONATE"])
        messages = {name: event(name, REALM, REALM, REALM_ID) for name in self.known}
        written = [name for name in self.known if not dropped(messages[name], value)]
        self.assertEqual(written, ["REGISTER", "IMPERSONATE"])

    def test_naming_the_sign_in_writes_the_sign_ins_of_every_client(self) -> None:
        value = self.value(REALM_ID, types=["LOGIN"])
        self.assertEqual(self.signed_in(value), self.clients)

    def test_failures_and_admin_events_are_never_dropped(self) -> None:
        value = self.value(REALM_ID, types=[])
        names = [f"{name}_ERROR" for name in self.known]
        messages = [event(name, REALM, REALM, REALM_ID) for name in names]
        messages.append(messages[0].replace("type=", "operationType="))
        self.assertEqual([m for m in messages if dropped(m, value)], [])

    def test_a_list_of_every_type_leaves_a_value_keycloak_starts_with(self) -> None:
        self.assertEqual(self.value(REALM_ID, types=self.known), "inherit")


if __name__ == "__main__":
    unittest.main()
