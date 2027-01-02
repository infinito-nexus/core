from __future__ import annotations

import unittest
from types import SimpleNamespace

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    StrictUndefined,
    select_autoescape,
)

from utils.cache.files import PROJECT_ROOT

SECURE_ISSUER = "https://auth.example/realms/main"
PLAINTEXT_ISSUER = "http://auth.onion/realms/main"
ROOMS = "!a:example.org,!b:example.org"
RETIRED = {
    "HERMES_DASHBOARD",
    "HERMES_DASHBOARD_PORT",
    "HERMES_DASHBOARD_PUBLIC_URL",
}
SIGN_IN = {
    "HERMES_DASHBOARD_BASIC_AUTH_USERNAME": "owner",
    "HERMES_DASHBOARD_BASIC_AUTH_PASSWORD": "sample-password",
    "HERMES_DASHBOARD_BASIC_AUTH_SECRET": "sample-signing-key",
}
SINGLE_SIGN_ON = {
    "HERMES_DASHBOARD_OIDC_ISSUER": SECURE_ISSUER,
    "HERMES_DASHBOARD_OIDC_CLIENT_ID": "sample-client",
    "HERMES_DASHBOARD_OIDC_CLIENT_SECRET": "sample-client-key",
}
CONFIG = {
    "services.sso.oidc.clients.web": SINGLE_SIGN_ON["HERMES_DASHBOARD_OIDC_CLIENT_ID"],
    "secrets.credentials.oidc_client_secret": SINGLE_SIGN_ON[
        "HERMES_DASHBOARD_OIDC_CLIENT_SECRET"
    ],
}


def _lookup(kind: str, *terms: str) -> SimpleNamespace | str:
    if kind == "config":
        return CONFIG[terms[-1]]
    return {
        "volume": SimpleNamespace(target="/opt/seed/config.yaml"),
        "users": SimpleNamespace(username="owner"),
    }[kind]


def rendered(
    webui: bool,
    sso: bool = False,
    issuer: str = SECURE_ISSUER,
    mode: str = "auto",
    rooms: str = "",
) -> dict:
    """Args:
        webui: value of HERMES_WEBUI_ENABLED.
        sso: value of HERMES_SSO_ENABLED.
        issuer: issuer address of the realm.
        mode: value of HERMES_MATRIX_E2EE_MODE.
        rooms: value of HERMES_MATRIX_FREE_RESPONSE_ROOMS.

    Returns:
        The variables of the rendered environment file by name.
    """
    env = Environment(
        loader=ChoiceLoader(
            [
                DictLoader({"roles/sys-svc-container/templates/env.j2": ""}),
                FileSystemLoader(str(PROJECT_ROOT)),
            ]
        ),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
    )
    env.filters["bool"] = bool
    env.filters["dotenv_quote"] = str
    env.filters["path_join"] = "/".join
    text = env.get_template("roles/web-app-hermes/templates/env.j2").render(
        application_id="web-app-hermes",
        lookup=_lookup,
        HERMES_CONFIG_CONTAINER_PATH="/opt/data/config.yaml",
        HERMES_PORT_INTERNAL=8642,
        HERMES_API_SERVER_KEY="sample-api-key",
        HERMES_WEBUI_ENABLED=webui,
        HERMES_WEBUI_PASSWORD=SIGN_IN["HERMES_DASHBOARD_BASIC_AUTH_PASSWORD"],
        HERMES_WEBUI_SESSION_SECRET=SIGN_IN["HERMES_DASHBOARD_BASIC_AUTH_SECRET"],
        HERMES_SSO_ENABLED=sso,
        OIDC={"CLIENT": {"ISSUER_URL": issuer}},
        HERMES_LITELLM_ENABLED=False,
        HERMES_MCP_SERVERS=[],
        HOST_TIMEZONE="UTC",
        HERMES_MATRIX_E2EE_MODE=mode,
        HERMES_MATRIX_RECOVERY_KEY_OUTPUT_FILE="/opt/data/key.txt",
        HERMES_MATRIX_FREE_RESPONSE_ROOMS=rooms,
    )
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def _webui_only(variables: dict) -> dict:
    return {
        name: value
        for name, value in variables.items()
        if name.startswith("HERMES_DASHBOARD")
    }


class TestSignIn(unittest.TestCase):
    def test_without_keycloak_name_password_and_signing_key_reach_the_page(
        self,
    ) -> None:
        self.assertEqual(SIGN_IN, _webui_only(rendered(True)))

    def test_a_secure_realm_adds_its_sign_in_beside_the_password(self) -> None:
        self.assertEqual(
            SIGN_IN | SINGLE_SIGN_ON, _webui_only(rendered(True, sso=True))
        )

    def test_a_plaintext_realm_leaves_the_password_alone(self) -> None:
        self.assertEqual(
            SIGN_IN, _webui_only(rendered(True, sso=True, issuer=PLAINTEXT_ISSUER))
        )

    def test_the_dashboard_process_never_starts(self) -> None:
        for webui in (True, False):
            with self.subTest(webui=webui):
                self.assertEqual(set(), RETIRED & set(rendered(webui)))

    def test_without_the_switch_no_sign_in_secret_enters_the_container(self) -> None:
        self.assertEqual({}, _webui_only(rendered(False, sso=True)))

    def test_the_api_keeps_its_key_on_both_sides_of_the_switch(self) -> None:
        for webui in (True, False):
            with self.subTest(webui=webui):
                self.assertEqual("sample-api-key", rendered(webui)["API_SERVER_KEY"])


class TestMatrix(unittest.TestCase):
    def test_off_still_renders_an_explicit_mode(self) -> None:
        values = rendered(False, mode="off")
        self.assertEqual("off", values["MATRIX_E2EE_MODE"])
        self.assertNotIn("MATRIX_RECOVERY_KEY_OUTPUT_FILE", values)

    def test_auto_leaves_the_mode_to_the_seed_hook(self) -> None:
        values = rendered(False)
        self.assertNotIn("MATRIX_E2EE_MODE", values)
        self.assertEqual("auto", values["HERMES_MATRIX_E2EE_MODE"])

    def test_the_container_gets_the_rooms_for_the_hook(self) -> None:
        values = rendered(False, mode="required", rooms=ROOMS)
        self.assertEqual(ROOMS, values["MATRIX_FREE_RESPONSE_ROOMS"])


if __name__ == "__main__":
    unittest.main()
