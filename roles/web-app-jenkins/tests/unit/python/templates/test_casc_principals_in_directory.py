# covers: roles/web-app-jenkins/** roles/web-app-jenkins/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
"""The Jenkins ldap realm finds every granted user; the MCP owner stays non-login.

Jenkins impersonates an API token holder through the active security realm
before it authorises the request. The ldap realm searches the directory for
that name, so a Jenkins-local account gets "User ... not found in directory"
and the token is answered with 401 (MCP probe, CI run 46742115623). The MCP
owner therefore needs a directory entry, while the MCP contract keeps it a
non-login identity: no password and no Keycloak account.
"""

from __future__ import annotations

import importlib.util
import json
import re
import unittest
from functools import cache
from typing import TYPE_CHECKING, Any

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.reserved_users import (
    directory_users,
    non_reserved_users,
    reserved_usernames,
)
from utils.cache.users import get_user_defaults
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_MCP, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Mapping

APPLICATION_ID = "web-app-jenkins"
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
OPENLDAP = PROJECT_ROOT / "roles" / "svc-db-openldap"
CASC = f"roles/{APPLICATION_ID}/templates/casc.yaml.j2"
LDAP_VARS = PROJECT_ROOT / "group_vars" / "all" / "12_ldap.yml"
LDAP_FILTER = OPENLDAP / "filter_plugins" / "ldap_user_entries.py"
AUXILIARY_TASK = OPENLDAP / "tasks" / "05_update.yml"
DN_BASE = "dc=example,dc=org"
AUXILIARY = ["infinitoUser"]
STUB = "stub"


@cache
def ldap_filters() -> Any:
    spec = importlib.util.spec_from_file_location("ldap_user_entries", LDAP_FILTER)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def environment() -> Environment:
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = bool
    env.filters["to_json"] = json.dumps
    env.filters["directory_users"] = directory_users
    env.filters.update(ldap_filters().FilterModule().filters())
    return env


def users() -> dict[str, Any]:
    return get_user_defaults(roles_dir=str(PROJECT_ROOT / "roles"))


def _walk(mapping: Mapping[str, Any], path: str) -> Any:
    node: Any = mapping
    for part in path.split("."):
        node = node[part]
    return node


def lookup(kind: str, *args: Any, **_kwargs: Any) -> Any:
    if kind == "users":
        return users()[args[0]] if args else users()
    if kind == "config" and args[0] == APPLICATION_ID:
        mcp = load_yaml_any(str(ROLE / ROLE_FILE_META_MCP))
        return _walk({"mcp": mcp}, args[1])
    if kind in ("config", "tls"):
        return STUB
    raise AssertionError(f"unexpected lookup {kind!r}")


def render_var(role: Any, name: str, **variables: Any) -> Any:
    value = load_yaml_any(str(role / ROLE_FILE_VARS_MAIN))[name]
    if not isinstance(value, str):
        return value
    return (
        environment()
        .from_string(value)
        .render(application_id=role.name, lookup=lookup, **variables)
    )


def openldap_users() -> dict[str, Any]:
    template = load_yaml_any(str(OPENLDAP / ROLE_FILE_VARS_MAIN))["OPENLDAP_USERS"]
    expression = template.strip().removeprefix("{{").removesuffix("}}")
    return environment().compile_expression(expression)(lookup=lookup)


def ldap_layout() -> dict[str, Any]:
    data = load_yaml_any(str(LDAP_VARS))
    helpers = {
        key: value
        for key, value in data.items()
        if key.startswith("_ldap_") and isinstance(value, str) and "{{" not in value
    }

    def render(path: str) -> str:
        return (
            environment()
            .from_string(_walk(data["LDAP"], path))
            .render(LDAP_DN_BASE=DN_BASE, **helpers)
        )

    return {
        "DN": {
            "ROOT": render("DN.ROOT"),
            "ADMINISTRATOR": {"DATA": STUB},
            "OU": {"USERS": render("DN.OU.USERS")},
        },
        "OU": {"USERS": render("OU.USERS"), "ROLES": render("OU.ROLES")},
        "USER": {
            "ATTRIBUTES": {
                "ID": render("USER.ATTRIBUTES.ID"),
                "FULLNAME": render("USER.ATTRIBUTES.FULLNAME"),
                "MAIL": render("USER.ATTRIBUTES.MAIL"),
            },
            "OBJECTS": {"STRUCTURAL": _walk(data["LDAP"], "USER.OBJECTS.STRUCTURAL")},
        },
        "BIND_CREDENTIAL": STUB,
        "SERVER": {"URI": STUB},
    }


def render_ldap_casc(ldap: Mapping[str, Any]) -> dict[str, Any]:
    rendered = (
        environment()
        .get_template(CASC)
        .render(
            SOFTWARE_NAME="Infinito.Nexus",
            JENKINS_OIDC_ENABLED=False,
            JENKINS_LOGIN_LDAP=True,
            JENKINS_LOGIN_NATIVE=False,
            JENKINS_LOGIN_REGISTRATION=False,
            JENKINS_MCP_ENABLED=True,
            JENKINS_MCP_USERNAME=render_var(ROLE, "JENKINS_MCP_USERNAME"),
            JENKINS_MCP_RBAC_ROLE=render_var(ROLE, "JENKINS_MCP_RBAC_ROLE"),
            JENKINS_AUTHORIZATION_ROLES=render_var(ROLE, "JENKINS_AUTHORIZATION_ROLES"),
            LDAP=ldap,
            application_id=APPLICATION_ID,
            lookup=lookup,
        )
    )
    return load_yaml_str(rendered)["jenkins"]


def granted_users(casc: Mapping[str, Any]) -> list[str]:
    roles = casc["authorizationStrategy"]["roleBased"]["roles"]["global"]
    return [
        entry["user"] for role in roles for entry in role["entries"] if "user" in entry
    ]


def directory_entries(ldap: Mapping[str, Any]) -> list[dict[str, Any]]:
    return ldap_filters().openldap_user_entries(
        openldap_users(),
        ldap["USER"]["ATTRIBUTES"]["ID"],
        ldap["DN"]["OU"]["USERS"],
        ldap["USER"]["OBJECTS"]["STRUCTURAL"],
    )


def _dn(value: str) -> str:
    return ",".join(part.strip().lower() for part in value.split(","))


def realm_finds(
    realm: Mapping[str, Any], entries: list[dict[str, Any]], name: str
) -> bool:
    attribute, placeholder = realm["userSearch"].split("=", 1)
    wanted = placeholder.replace("{0}", name)
    base = _dn(f"{realm['userSearchBase']},{realm['rootDN']}")
    return any(
        _dn(entry["dn"]).endswith(f",{base}")
        and str(entry["attributes"].get(attribute)) == wanted
        for entry in entries
    )


def auxiliary_class_dns(ldap: Mapping[str, Any], entries: list[dict[str, Any]]) -> set:
    task = next(
        task for task in load_yaml_any(str(AUXILIARY_TASK)) if "ldap_entries" in task
    )
    id_attribute = ldap["USER"]["ATTRIBUTES"]["ID"]
    search = [
        {"dn": entry["dn"], id_attribute: entry["attributes"][id_attribute]}
        for entry in entries
    ]
    expression = task["ldap_entries"]["entries"].strip()
    planned = environment().compile_expression(
        expression.removeprefix("{{").removesuffix("}}")
    )(
        ldap_users_with_classes={"results": search},
        OPENLDAP_USERS=openldap_users(),
        LDAP=ldap,
        OPENLDAP_USER_AUXILIARY_CLASSES=AUXILIARY,
    )
    return {entry["dn"] for entry in planned}


class TestCascPrincipalsInDirectory(unittest.TestCase):
    def setUp(self) -> None:
        self.ldap = ldap_layout()
        self.entries = directory_entries(self.ldap)
        id_attribute = self.ldap["USER"]["ATTRIBUTES"]["ID"]
        self.owner_key = load_yaml_any(str(ROLE / ROLE_FILE_META_MCP))["credential"][
            "owner"
        ]
        self.owner_dn = next(
            entry["dn"]
            for entry in self.entries
            if entry["attributes"][id_attribute] == users()[self.owner_key]["username"]
        )

    def test_ldap_realm_finds_every_granted_user(self) -> None:
        casc = render_ldap_casc(self.ldap)
        realm = casc["securityRealm"]["ldap"]["configurations"][0]
        granted = granted_users(casc)
        self.assertIn(render_var(ROLE, "JENKINS_MCP_USERNAME"), granted)
        missing = [
            name for name in granted if not realm_finds(realm, self.entries, name)
        ]
        self.assertEqual(
            [],
            missing,
            "the ldap realm's user search finds no directory entry for these "
            "granted users, so Jenkins refuses their API tokens with 401",
        )

    def test_the_mcp_owner_entry_gets_no_password_even_when_created(self) -> None:
        planned = ldap_filters().openldap_user_passwords(
            openldap_users(),
            self.ldap["USER"]["ATTRIBUTES"]["ID"],
            self.ldap["DN"]["OU"]["USERS"],
            [self.owner_dn],
        )
        self.assertTrue(planned, "no directory user gets a password at all")
        self.assertNotIn(
            self.owner_dn,
            [entry["dn"] for entry in planned],
            "the MCP owner would get a userPassword, so a bind as it could succeed",
        )

    def test_the_mcp_owner_is_no_keycloak_login(self) -> None:
        self.assertNotIn(
            self.owner_key,
            non_reserved_users(users()),
            "the MCP owner would be seeded into the Keycloak realm",
        )
        self.assertIn(
            re.escape(users()[self.owner_key]["username"]),
            reserved_usernames(users()),
            "the MCP owner's username would be open for Keycloak registration",
        )
        federated = auxiliary_class_dns(self.ldap, self.entries)
        self.assertTrue(federated, "no directory entry gets the auxiliary classes")
        self.assertNotIn(
            self.owner_dn,
            federated,
            "the MCP owner entry would get every Keycloak user object class, "
            "so the LDAP federation would import it",
        )


if __name__ == "__main__":
    unittest.main()
