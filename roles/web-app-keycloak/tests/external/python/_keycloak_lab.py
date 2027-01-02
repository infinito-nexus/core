"""A real Keycloak with its database and the role's realm, accounts in Keycloak only."""

from __future__ import annotations

import base64
import importlib
import json
import secrets
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import requests

from tests.utils.compose_lab import image
from utils.cache.files import PROJECT_ROOT

if TYPE_CHECKING:
    from tests.utils.compose_lab import Stack

PROGRAMS = PROJECT_ROOT / "roles/web-app-keycloak/files/python"
sys.path[:0] = [str(PROGRAMS), str(PROGRAMS / "workspace")]

organization = importlib.import_module("organization")
keycloak_admin = importlib.import_module("keycloak_admin")

UNIT = "roles.web-app-keycloak.tests.unit.python"
_realm = importlib.import_module(f"{UNIT}.templates.test_realm_import_json")
_env = importlib.import_module(f"{UNIT}.templates.test_backchannel_tls")

FIXTURES = Path(__file__).parent / "fixtures"
REALM = "example.com"
SERVER = ("keycloak", 8080, f"/realms/{REALM}")
INSIDE = "http://keycloak:8080"
WORKSPACES = "workspaces"
MEMBERS = "workspace-members"
SHOP = "shop"
CLAIM = _realm.ROLE_VARS["KEYCLOAK_WORKSPACE_ROLES_CLAIM"]


class KeycloakLab:
    """
    Args:
        stack: the stack the server joins.
        mail: whether the realm lets people change their address, as it does
            wherever Keycloak can send mail.
        settings: environment variables replacing those of the role.
    """

    def __init__(self, stack: Stack, mail: bool = False, **settings: str) -> None:
        self.stack = stack
        organizations = _realm.organizations_context(True, "")
        overrides = {
            "KEYCLOAK_LDAP_ENABLED": False,
            "KEYCLOAK_EMAIL_SMTP": mail,
            "KEYCLOAK_EMAIL_VERIFY": mail,
            "KEYCLOAK_EMAIL_UPDATE_ENABLED": mail,
            **organizations,
        }
        realm = stack.folder / "realm.json"
        realm.write_text(_realm.render([], overrides=overrides))
        password = secrets.token_hex(16)
        env = _env.render_env(False, False) | {
            "KC_DB": "postgres",
            "KC_DB_URL": "jdbc:postgresql://keycloak-database:5432/keycloak",
            "KC_DB_USERNAME": "keycloak",
            "KC_DB_PASSWORD": password,
            **settings,
        }
        variables = stack.folder / "keycloak.env"
        variables.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
        stack.folder.chmod(0o755)
        self.shop_secret = secrets.token_hex(16)
        self.passwords: dict[str, str] = {}
        self.login = (
            env["KC_BOOTSTRAP_ADMIN_USERNAME"],
            env["KC_BOOTSTRAP_ADMIN_PASSWORD"],
        )
        stack.add(
            FIXTURES / "compose.yml",
            LAB_POSTGRES_IMAGE=image("svc-db-postgres", "postgres"),
            LAB_KEYCLOAK_IMAGE=image("web-app-keycloak", "keycloak"),
            LAB_KEYCLOAK_DB_PASSWORD=password,
            LAB_KEYCLOAK_ENV=str(variables),
            LAB_KEYCLOAK_REALM=str(realm),
        )

    @property
    def secret(self) -> str:
        return _realm.MEMBERS_CLIENT_SECRET

    def url(self) -> str:
        return self.stack.url(*SERVER[:2])

    def start(self) -> None:
        """Start the server and open the admin API to the member tasks as
        ``tasks/utils/admin_api_scope.yml`` does after the import.
        """
        self.stack.start(*SERVER)
        kc = self.admin()
        name = _realm.ROLE_VARS["KEYCLOAK_ADMIN_API_SCOPE"]
        (scope,) = [s for s in kc.call("GET", "client-scopes")[0] if s["name"] == name]
        client = organization.client_uuid(kc, MEMBERS)
        kc.call("PUT", f"clients/{client}/default-client-scopes/{scope['id']}")

    def restart(self) -> None:
        """Restart the server and wait for the realm."""
        self.stack.restart(*SERVER)

    def admin(self) -> keycloak_admin.Keycloak:
        """
        Returns:
            A client with the rights of the administrator.
        """
        return keycloak_admin.Keycloak(self.url(), REALM, *self.login)

    def members(self) -> keycloak_admin.ServiceAccount:
        """
        Returns:
            A client with the rights the ``members`` tasks have.
        """
        return keycloak_admin.ServiceAccount(self.url(), REALM, MEMBERS, self.secret)

    def add_user(self, name: str) -> str:
        """
        Args:
            name: the name of a new account, which exists in Keycloak only.

        Returns:
            Its id.
        """
        return self.admin().call(
            "POST",
            "users",
            {
                "username": name,
                "email": f"{name}@example.com",
                "emailVerified": True,
                "firstName": name,
                "lastName": "Example",
                "enabled": True,
            },
        )[1]

    def add_workspace(self, workspace: str) -> str:
        """
        Args:
            workspace: the id of a new workspace.

        Returns:
            The id of its organization.
        """
        kc = self.admin()
        organization.apply(kc, workspace, WORKSPACES)
        return organization.find(kc, workspace)["id"]

    def join(self, org: str, user: str, role: str) -> None:
        """
        Args:
            org: the id of an organization.
            user: the id of an account.
            role: the role it gets there.
        """
        kc = self.members()
        kc.call("POST", f"organizations/{org}/members", user)
        group = organization.groups(kc, org)[role]["id"]
        kc.call("PUT", f"organizations/{org}/groups/{group}/members/{user}")

    def add_shop(self) -> None:
        """Add a client that signs people in and asks for their workspace roles."""
        kc = self.admin()
        client = {
            "clientId": SHOP,
            "secret": self.shop_secret,
            "directAccessGrantsEnabled": True,
        }
        uuid = kc.call("POST", "clients", client)[1]
        (scope,) = [s for s in kc.call("GET", "client-scopes")[0] if s["name"] == CLAIM]
        kc.call("PUT", f"clients/{uuid}/default-client-scopes/{scope['id']}")

    def sign_in(self, name: str) -> dict:
        """
        Args:
            name: an account of :meth:`add_user`.

        Returns:
            The answer of the token endpoint of a new session.
        """
        if name not in self.passwords:
            kc = self.admin()
            (user,) = kc.call("GET", f"users?username={name}&exact=true")[0]
            self.passwords[name] = f"Aa1!{secrets.token_hex(16)}"
            login = {"type": "password", "value": self.passwords[name]}
            kc.call("PUT", f"users/{user['id']}/reset-password", login)
        return self._token(
            grant_type="password",
            username=name,
            password=self.passwords[name],
            scope="openid organization:*",
        )

    def refresh(self, answer: dict) -> dict:
        """
        Args:
            answer: an answer of the token endpoint.

        Returns:
            The next one of the same session.
        """
        return self._token(
            grant_type="refresh_token", refresh_token=answer["refresh_token"]
        )

    def _token(self, **fields: str) -> dict:
        answer = requests.post(
            f"{self.url()}/realms/{REALM}/protocol/openid-connect/token",
            data={"client_id": SHOP, "client_secret": self.shop_secret, **fields},
            timeout=30,
        )
        if not answer.ok:
            raise AssertionError(f"{fields['grant_type']}: {answer.text}")
        return answer.json()


def workspace_roles(answer: dict) -> list[str]:
    """
    Args:
        answer: an answer of the token endpoint.

    Returns:
        The workspace roles its access token names.
    """
    body = answer["access_token"].split(".")[1]
    claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    return sorted(claims.get(CLAIM, []))
