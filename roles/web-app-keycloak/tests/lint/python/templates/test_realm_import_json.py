from __future__ import annotations

import importlib
import json
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module(
    "roles.web-app-keycloak.tests.unit.python.templates.test_realm_import_json"
)
CONTEXT = _unit.CONTEXT
render = _unit.render
ALLOWED_ORIGINS_MAPPER = _unit.ALLOWED_ORIGINS_MAPPER
puts_allowed_origins_into_access_tokens = _unit.puts_allowed_origins_into_access_tokens

ROLE_DIR = PROJECT_ROOT / "roles/web-app-keycloak"
CLIENT_APPS = sorted(
    path.parts[-4]
    for path in PROJECT_ROOT.glob("roles/*/templates/keycloak/clients.json.j2")
)
OWN_CLIENT_SECRET = "oidc_client_secret"
REALM_MANAGEMENT = "realm-management"
OPEN_GRANTS = (
    "implicitFlowEnabled",
    "directAccessGrantsEnabled",
    "serviceAccountsEnabled",
)
EVENT_SETTINGS = {
    "eventsEnabled": False,
    "eventsListeners": ["jboss-logging"],
    "enabledEventTypes": [],
    "adminEventsEnabled": True,
    "adminEventsDetailsEnabled": False,
}


def realm_managing_service_accounts(realm: dict) -> list[str]:
    """
    Args:
        realm: the parsed realm render.

    Returns:
        The service-account users that hold a realm-management role.
    """
    return [
        user["username"]
        for user in realm["users"]
        if "serviceAccountClientId" in user
        and user.get("clientRoles", {}).get(REALM_MANAGEMENT)
    ]


def open_grants_of_login_clients(realm: dict) -> list[str]:
    """
    Args:
        realm: the parsed realm render.

    Returns:
        The ways past the login page of every client people sign in with.
    """
    return [
        f"{client['clientId']}: {grant}"
        for client in realm["clients"]
        if client.get("standardFlowEnabled")
        for grant in OPEN_GRANTS
        if client.get(grant)
    ]


def unchecked_secrets(realm: dict) -> list[str]:
    """
    Args:
        realm: the parsed realm render.

    Returns:
        The clients whose applications send a secret Keycloak never asks for.
    """
    return [
        client["clientId"]
        for client in realm["clients"]
        if client.get("publicClient")
        and ("secret" in client or client["clientId"] == CONTEXT["KEYCLOAK_CLIENT_ID"])
    ]


class TestLoginClients(unittest.TestCase):
    def setUp(self) -> None:
        self.realm = json.loads(render([], client_apps=CLIENT_APPS))

    def test_people_sign_in_through_the_code_flow_only(self) -> None:
        self.assertEqual(open_grants_of_login_clients(self.realm), [])

    def test_an_open_grant_on_a_login_client_is_caught(self) -> None:
        for client in self.realm["clients"]:
            if not client.get("standardFlowEnabled"):
                continue
            for grant in OPEN_GRANTS:
                with self.subTest(client=client["clientId"], grant=grant):
                    changed = {"clients": [{**client, grant: True}]}
                    self.assertEqual(
                        open_grants_of_login_clients(changed),
                        [f"{client['clientId']}: {grant}"],
                    )

    def test_keycloak_asks_for_every_secret_an_application_sends(self) -> None:
        self.assertEqual(unchecked_secrets(self.realm), [])

    def test_a_public_shared_client_is_caught_without_its_secret_too(self) -> None:
        shared = {"clientId": CONTEXT["KEYCLOAK_CLIENT_ID"], "publicClient": True}
        self.assertEqual(unchecked_secrets({"clients": [shared]}), [shared["clientId"]])

    def test_a_secret_on_a_public_client_is_caught(self) -> None:
        for client in self.realm["clients"]:
            if "secret" not in client:
                continue
            with self.subTest(client=client["clientId"]):
                changed = {"clients": [{**client, "publicClient": True}]}
                self.assertEqual(unchecked_secrets(changed), [client["clientId"]])


class TestLogoutTrustBoundary(unittest.TestCase):
    def setUp(self) -> None:
        self.realm = json.loads(render([], client_apps=CLIENT_APPS))

    def test_every_client_renders_on_the_shared_or_its_own_credential(self) -> None:
        secrets = {
            client["secret"]
            for client in self.realm["clients"]
            if client.get("protocol") == "openid-connect" and "secret" in client
        }
        self.assertEqual(
            secrets, {CONTEXT["OIDC"]["CLIENT"]["SECRET"], OWN_CLIENT_SECRET}
        )

    def test_no_service_account_user_holds_a_realm_management_role(self) -> None:
        self.assertEqual(realm_managing_service_accounts(self.realm), [])

    def test_a_realm_management_grant_to_a_service_account_is_caught(self) -> None:
        self.realm["users"].append(
            {
                "username": "service-account-planted",
                "serviceAccountClientId": "planted",
                "clientRoles": {REALM_MANAGEMENT: ["manage-users"]},
            }
        )
        self.assertEqual(
            realm_managing_service_accounts(self.realm), ["service-account-planted"]
        )

    def _shared_client(self) -> dict:
        return next(
            c
            for c in self.realm["clients"]
            if c["clientId"] == CONTEXT["KEYCLOAK_CLIENT_ID"]
        )

    def _web_origins_scope(self) -> dict:
        return next(s for s in self.realm["clientScopes"] if s["name"] == "web-origins")

    def test_the_shared_client_carries_no_mapper_of_its_own(self) -> None:
        self.assertNotIn("protocolMappers", self._shared_client())

    def test_the_shared_client_keeps_allowed_origins_out_of_its_tokens(self) -> None:
        self.assertFalse(puts_allowed_origins_into_access_tokens(self._shared_client()))

    def test_an_allowed_origins_mapper_on_the_shared_client_is_caught(self) -> None:
        client = self._shared_client()
        client["protocolMappers"] = [
            {
                "protocolMapper": ALLOWED_ORIGINS_MAPPER,
                "config": {"access.token.claim": "true"},
            }
        ]
        self.assertTrue(puts_allowed_origins_into_access_tokens(client))

    def test_the_web_origins_scope_keeps_allowed_origins_out_of_access_tokens(
        self,
    ) -> None:
        self.assertFalse(
            puts_allowed_origins_into_access_tokens(self._web_origins_scope())
        )

    def test_allowed_origins_in_the_web_origins_scope_is_caught(self) -> None:
        scope = self._web_origins_scope()
        for mapper in scope["protocolMappers"]:
            mapper["config"]["access.token.claim"] = "true"
        self.assertTrue(puts_allowed_origins_into_access_tokens(scope))

    def test_only_the_dashboard_client_puts_allowed_origins_into_access_tokens(
        self,
    ) -> None:
        self.assertEqual(
            [
                c["clientId"]
                for c in self.realm["clients"]
                if puts_allowed_origins_into_access_tokens(c)
            ],
            ["dashboard"],
            "the fake config lookup answers the last segment of the client path",
        )

    def test_no_logout_client_joins_the_realm(self) -> None:
        self.assertNotIn("web-svc-logout", CLIENT_APPS)
        client_ids = {client["clientId"] for client in self.realm["clients"]}
        self.assertFalse({cid for cid in client_ids if "logout" in cid})

    def test_the_realm_keeps_its_event_settings(self) -> None:
        self.assertEqual(
            {key: self.realm[key] for key in EVENT_SETTINGS}, EVENT_SETTINGS
        )
        self.assertNotIn("eventsExpiration", self.realm)

    def test_the_realm_enables_fine_grained_admin_permissions(self) -> None:
        self.assertIs(self.realm["adminPermissionsEnabled"], True)

    def test_the_account_api_stays_open_to_the_users_own_token(self) -> None:
        default_roles = next(
            role
            for role in self.realm["roles"]["realm"]
            if role["name"] == f"default-roles-{CONTEXT['KEYCLOAK_REALM']}"
        )
        self.assertIn(
            "manage-account", default_roles["composites"]["client"]["account"]
        )
        self.assertIn(
            "account", {client["clientId"] for client in self.realm["clients"]}
        )


class TestTotpEnforcement(unittest.TestCase):
    def test_required_actions_converge_before_any_user_is_created_or_imported(
        self,
    ) -> None:
        routines = load_yaml_any(
            str(ROLE_DIR / "tasks/03_manager_ops/update_routines.yml")
        )
        includes = [
            str(task.get("include_tasks", ""))
            for routine in routines
            for task in routine.get("block", [routine])
        ]
        required = next(
            i for i, path in enumerate(includes) if "12_required_actions" in path
        )
        creators = [
            i
            for i, path in enumerate(includes)
            if any(step in path for step in ("06_users", "03_ldap", "14_email_policy"))
        ]
        self.assertTrue(creators)
        self.assertLess(required, min(creators))


if __name__ == "__main__":
    unittest.main()
