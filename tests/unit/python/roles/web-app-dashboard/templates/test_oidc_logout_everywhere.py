from __future__ import annotations

import json
import unittest
import urllib.parse
from functools import cache

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any, load_yaml_str
from utils.i18n.extract import logout_context
from utils.i18n.keyed import keyed_catalogue
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-app-dashboard"
TEMPLATE = "templates/javascript/oidc.js.j2"
MENU = "templates/menu/header.yml.j2"
CATALOGUE = PROJECT_ROOT / "roles" / "web-app-keycloak" / "files" / "logout_i18n.yml"
DASHBOARD = "https://dashboard.example.test/"
KEYCLOAK = "https://auth.example.test"
REALM = "example.test"
ADAPTER = "data:text/javascript," + urllib.parse.quote(
    "export default function Keycloak(config) { return globalThis.__fakeKeycloak(config); }"
)


def _services(path: str):
    node = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
    for key in path.removeprefix("services.").split("."):
        node = node[key]
    return node


def _lookup(name, *args, **_kwargs):
    if name == "config" and args[1] == "services.tor.enabled":
        return False
    if name == "debug" and not args:
        return False
    if name == "tls":
        return DASHBOARD.rstrip("/")
    if name == "asset":
        return ADAPTER
    raise AssertionError(f"unexpected lookup {name}{args}")


LOGOUT_URL = f"{KEYCLOAK}/realms/{REALM}/protocol/openid-connect/logout"


@cache
def _logout_i18n() -> dict[str, dict[str, str]]:
    return keyed_catalogue(
        PROJECT_ROOT, logout_context, load_yaml(CATALOGUE), PROJECT_ROOT, "core"
    )


def _context() -> dict:
    role_vars = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    return {
        "lookup": _lookup,
        "application_id": "web-app-dashboard",
        "domain": "dashboard.example.test",
        "ORGANIZATION": "Example",
        "DOMAIN_PRIMARY": "example.test",
        "OIDC": {
            "URL": KEYCLOAK,
            "CLIENT": {
                "REALM": REALM,
                "ID": REALM,
                "LOGOUT_URL": LOGOUT_URL,
                "ACCOUNT": {
                    "PROFILE_URL": f"{KEYCLOAK}/realms/{REALM}/account/#/personal-info",
                    "SECURITY_URL": f"{KEYCLOAK}/realms/{REALM}/account/#/security",
                },
            },
        },
        "DASHBOARD_APP_BASE_URL": DASHBOARD,
        "DASHBOARD_APPLICATION_ID": "web-app-dashboard",
        "DASHBOARD_OIDC_ENABLED": True,
        "DASHBOARD_KEYCLOAK_IFRAME_ENABLED": False,
        "DASHBOARD_KEYCLOAK_LOGIN_URL": f"{KEYCLOAK}/realms/{REALM}/protocol/openid-connect/auth",
        "DASHBOARD_OIDC_CLIENT_ID": _services("services.sso.oidc.clients.dashboard"),
        "DASHBOARD_LOCATION_SILENT_CHECK": role_vars["DASHBOARD_LOCATION_SILENT_CHECK"],
        "DASHBOARD_LOGOUT_EVERYWHERE_MARKER": _services(
            "services.sso.oidc.logout_everywhere"
        ),
        "DASHBOARD_LOGOUT_EVERYWHERE_CLASS": role_vars[
            "DASHBOARD_LOGOUT_EVERYWHERE_CLASS"
        ],
        "DASHBOARD_LOGOUT_I18N": _logout_i18n(),
        "RBAC": {"GROUP": {"CLAIM": "groups"}},
    }


def _render(template: str) -> str:
    env = Environment(
        loader=FileSystemLoader(str(ROLE)),
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["to_json"] = lambda value: json.dumps(value, ensure_ascii=False)
    env.filters["bool"] = bool
    env.filters["network_of"] = lambda _domain: "clearnet"
    return env.get_template(template).render(**_context())


@cache
def _account_items() -> dict[str, dict]:
    """Return the Account menu items of the rendered header, keyed by name."""
    header = load_yaml_str(_render(MENU))["header"]["children"]
    account = next(item for item in header if item.get("name") == "Account")
    return {item["name"]: item for item in account["children"]}


def _item(choice: str) -> dict:
    return _account_items()[_logout_i18n()["en"][choice]]


class TestAccountMenuChoices(unittest.TestCase):
    def test_this_device_is_a_plain_link_to_the_confirmation_page(self) -> None:
        self.assertEqual(_item("choice_device")["url"], LOGOUT_URL)
        self.assertNotIn("id_token_hint", _item("choice_device")["url"])
        self.assertEqual(_item("choice_device")["target"], "_top")
        self.assertNotIn("onclick", _item("choice_device"))

    def test_this_device_carries_no_marker_the_dashboard_intercepts(self) -> None:
        self.assertNotIn(
            _context()["DASHBOARD_LOGOUT_EVERYWHERE_CLASS"],
            _item("choice_device")["icon"]["class"].split(),
        )

    def test_everywhere_leads_to_the_dashboard_marker(self) -> None:
        self.assertEqual(
            _item("choice_everywhere")["url"],
            DASHBOARD + _services("services.sso.oidc.logout_everywhere"),
        )
        self.assertIn(
            _context()["DASHBOARD_LOGOUT_EVERYWHERE_CLASS"],
            _item("choice_everywhere")["icon"]["class"].split(),
        )


if __name__ == "__main__":
    unittest.main()
