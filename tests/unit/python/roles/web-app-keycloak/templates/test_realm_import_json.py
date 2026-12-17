from __future__ import annotations

import importlib.util
import json
import re
import unittest

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/web-app-keycloak"
IMPORT_DIR = ROLE_DIR / "templates/import"


def role_filters() -> dict:
    """Load the role's own Jinja filters the realm import relies on."""
    spec = importlib.util.spec_from_file_location(
        "keycloak_ldap_filters", ROLE_DIR / "filter_plugins/ldap_filters.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.FilterModule().filters()


APP_URL = "https://suite.crm.example.com"
ONION_URL = "http://suite.crm." + "a" * 56 + ".onion"

CONTEXT = {
    "KEYCLOAK_REALM": "example.com",
    "KEYCLOAK_REALM_URL": "https://auth.example.com/realms/example.com",
    "KEYCLOAK_CLIENT_ID": "example.com",
    "KEYCLOAK_REDIRECT_URIS": ["https://suite.crm.example.com/*"],
    "KEYCLOAK_WEB_ORIGINS": ["https://suite.crm.example.com"],
    "KEYCLOAK_POST_LOGOUT_URIS": "+",
    "KEYCLOAK_FRONTCHANNEL_LOGOUT_URL": "https://logout.example.com",
    "KEYCLOAK_RBAC_GROUP_CLAIM": "groups",
    "KEYCLOAK_RECAPTCHA_KEY": "",
    "KEYCLOAK_RECAPTCHA_SECRET": "",
    "KEYCLOAK_RECAPTCHA_ENABLED": False,
    "KEYCLOAK_REALM_TOTP_ENABLED": False,
    "KEYCLOAK_REGISTRATION_OPEN": False,
    "KEYCLOAK_LDAP_ENABLED": True,
    "KEYCLOAK_MOODLE_ENABLED": True,
    "KEYCLOAK_RESERVED_USERNAMES_REGEX": "^(root|admin)$",
    "IAM_USERNAME_MAX_LENGTH": 20,
    "KEYCLOAK_LDAP_USER_OBJECT_CLASSES": "inetOrgPerson, organizationalPerson",
    "KEYCLOAK_LDAP_CMP_NAME": "ldap",
    "KEYCLOAK_LDAP_URL": "ldap://openldap:389",
    "KEYCLOAK_LDAP_BIND_DN": "cn=admin,dc=example,dc=com",
    "KEYCLOAK_LDAP_BIND_PW": "secret",
    "KEYCLOAK_LDAP_CONNECTION_POOLING": "true",
    "KEYCLOAK_LDAP_SYNC_CHANGES_PERIOD": "86400",
    "KEYCLOAK_LDAP_SYNC_FULL_PERIOD": "604800",
    "KEYCLOAK_RBAC_GROUP_NAME": "groups",
    "LDAP_ONLY": False,
    "OIDC": {
        "CLIENT": {"SECRET": "s3cret", "ID": "example.com"},
        "ATTRIBUTES": {"USERNAME": "preferred_username"},
    },
    "LDAP": {
        "DN": {
            "OU": {
                "USERS": "ou=users,dc=example,dc=com",
                "ROLES": "ou=roles,dc=example,dc=com",
            }
        },
        "RBAC": {"FLAVORS": ["groupOfNames"]},
        "USER": {
            "ATTRIBUTES": {
                "ID": "uid",
                "MAIL": "mail",
                "FULLNAME": "cn",
                "FIRSTNAME": "givenName",
                "SURNAME": "sn",
                "NEXTCLOUD_QUOTA": "nextcloudQuota",
                "SSH_PUBLIC_KEY": "sshPublicKey",
            }
        },
    },
}


def path_join(parts):
    head, *tail = list(parts)
    return "/".join([head.rstrip("/"), *[p.strip("/") for p in tail]])


def fake_lookup(name, *_args, **_kwargs):
    """Stub the lookups the realm import performs.

    Args:
        name: the lookup plugin the template asked for.
    """
    if name == "email":
        return {"enabled": False}
    if name == "config":
        return str(_args[-1]).rsplit(".", 1)[-1]
    if name == "network_urls":
        return [_args[0]]
    return APP_URL


def onion_sibling(url: str) -> list[str]:
    """
    Args:
        url: the URL lookup('network_urls') is asked for.

    Returns:
        The URL on clearnet and on the onion sibling of the SAML app's host.
    """
    if not url.startswith(APP_URL):
        return [url]
    return [url, ONION_URL + url.removeprefix(APP_URL)]


def render(
    saml_apps: list[str],
    client_apps: list[str] | None = None,
    network_urls=None,
) -> str:
    """
    Args:
        saml_apps: KEYCLOAK_SAML_APPS.
        client_apps: KEYCLOAK_DECLARED_CLIENT_APPS.
        network_urls: answer of lookup('network_urls', url); None serves one network.
    """

    def lookup(name, *args, **kwargs):
        if name == "network_urls" and network_urls is not None:
            return network_urls(*args)
        return fake_lookup(name, *args, **kwargs)

    env = Environment(
        loader=FileSystemLoader([str(IMPORT_DIR), str(PROJECT_ROOT)]),
        trim_blocks=True,
        keep_trailing_newline=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["path_join"] = path_join
    env.filters["to_json"] = json.dumps
    env.filters["bool"] = bool
    env.filters["regex_replace"] = lambda value, pattern, repl="": re.sub(
        pattern, repl, str(value)
    )
    env.filters.update(role_filters())
    return env.get_template("realm.json.j2").render(
        KEYCLOAK_SAML_APPS=saml_apps,
        KEYCLOAK_DECLARED_CLIENT_APPS=client_apps or [],
        lookup=lookup,
        application_id="web-app-keycloak",
        DOMAIN_PRIMARY="example.com",
        **CONTEXT,
    )


class TestRealmImportJson(unittest.TestCase):
    def test_app_declared_clients_join_the_realm(self) -> None:
        """An app in KEYCLOAK_DECLARED_CLIENT_APPS ships its own client fragment."""
        realm = json.loads(render([], client_apps=["web-app-stalwart"]))
        client_ids = [c["clientId"] for c in realm["clients"]]
        self.assertIn("webui", client_ids)
        self.assertIn("webmail", client_ids)

    def test_no_declaring_apps_means_no_extra_clients(self) -> None:
        with_apps = json.loads(render([], client_apps=["web-app-stalwart"]))
        without = json.loads(render([]))
        self.assertEqual(len(with_apps["clients"]) - len(without["clients"]), 2)

    def test_realm_is_valid_json_without_saml_apps(self) -> None:
        realm = json.loads(render([]))
        client_ids = [c["clientId"] for c in realm["clients"]]
        self.assertNotIn(path_join([APP_URL, "saml/metadata"]), client_ids)

    def test_the_declarative_profile_declares_uidnumber(self) -> None:
        """Keycloak drops writes to an attribute the profile does not declare, and
        the unmanaged-attribute policy is DISABLED by default, so an undeclared
        uidNumber leaves the mattermost-id mapper with nothing to emit and the
        OIDC callback fails on a user id of 0."""
        realm = json.loads(render([]))
        provider = realm["components"]["org.keycloak.userprofile.UserProfileProvider"]
        profile = json.loads(provider[0]["config"]["kc.user.profile.config"][0])
        declared = {attribute["name"] for attribute in profile["attributes"]}
        self.assertIn("uidNumber", declared)

    def test_the_username_length_follows_the_platform_limit(self) -> None:
        """Registration must refuse what the tightest consumer refuses, so the
        profile carries IAM_USERNAME_MAX_LENGTH rather than Keycloak's own 255."""
        realm = json.loads(render([]))
        provider = realm["components"]["org.keycloak.userprofile.UserProfileProvider"]
        profile = json.loads(provider[0]["config"]["kc.user.profile.config"][0])
        username = next(
            attribute
            for attribute in profile["attributes"]
            if attribute["name"] == "username"
        )
        self.assertEqual(
            username["validations"]["length"]["max"],
            CONTEXT["IAM_USERNAME_MAX_LENGTH"],
        )

    def test_only_an_admin_may_change_an_email_address(self) -> None:
        realm = json.loads(render([]))
        provider = realm["components"]["org.keycloak.userprofile.UserProfileProvider"]
        profile = json.loads(provider[0]["config"]["kc.user.profile.config"][0])
        email = next(
            attribute
            for attribute in profile["attributes"]
            if attribute["name"] == "email"
        )
        self.assertEqual(
            email["permissions"]["edit"],
            ["admin"],
            "applications resolve their account by this address and the realm does "
            "not verify a change, so a self-service edit takes over whichever account "
            "the typed address names",
        )
        self.assertEqual(email["permissions"]["view"], ["admin", "user"])

    def test_realm_is_valid_json_with_one_saml_app(self) -> None:
        realm = json.loads(render(["web-app-suitecrm"]))
        clients = {c["clientId"]: c for c in realm["clients"]}
        client = clients[path_join([APP_URL, "saml/metadata"])]
        self.assertEqual(client["protocol"], "saml")
        self.assertEqual(client["redirectUris"], [path_join([APP_URL, "saml/acs"])])

    def test_saml_client_accepts_the_assertion_consumer_of_every_network_sibling(
        self,
    ) -> None:
        realm = json.loads(render(["web-app-suitecrm"], network_urls=onion_sibling))
        client = next(c for c in realm["clients"] if c.get("protocol") == "saml")
        self.assertEqual(
            client["redirectUris"],
            [path_join([APP_URL, "saml/acs"]), path_join([ONION_URL, "saml/acs"])],
            "Keycloak checks the AssertionConsumerServiceURL of the request against "
            "redirectUris, so an onion login names an ACS it must list",
        )
        self.assertEqual(
            client["attributes"]["saml_assertion_consumer_url_post"],
            path_join([APP_URL, "saml/acs"]),
        )

    def test_realm_is_valid_json_with_several_saml_apps(self) -> None:
        realm = json.loads(render(["web-app-suitecrm", "web-app-other"]))
        saml = [c for c in realm["clients"] if c.get("protocol") == "saml"]
        self.assertEqual(len(saml), 2)

    def test_saml_client_omits_the_role_list_scope(self) -> None:
        realm = json.loads(render(["web-app-suitecrm"]))
        client = next(c for c in realm["clients"] if c.get("protocol") == "saml")
        self.assertEqual(client["defaultClientScopes"], [])

    def test_the_allowed_origins_mapper_stays_out_of_the_access_token(self) -> None:
        """The claim grows with every registered origin and rides along in
        X-Forwarded-Access-Token, where an app server's header limit ends the
        request; Keycloak's own CORS reads client.webOrigins, not the claim."""
        realm = json.loads(render([]))
        scope = next(s for s in realm["clientScopes"] if s["name"] == "web-origins")
        mapper = next(
            m
            for m in scope["protocolMappers"]
            if m["protocolMapper"] == "oidc-allowed-origins-mapper"
        )
        self.assertEqual(mapper["config"]["access.token.claim"], "false")
        self.assertEqual(mapper["config"]["introspection.token.claim"], "true")

    def test_saml_client_maps_the_username_attribute_the_app_reads(self) -> None:
        realm = json.loads(render(["web-app-suitecrm"]))
        client = next(c for c in realm["clients"] if c.get("protocol") == "saml")
        names = {
            m["config"]["attribute.name"]
            for m in client["protocolMappers"]
            if m["name"] == "username"
        }
        self.assertEqual(names, {CONTEXT["OIDC"]["ATTRIBUTES"]["USERNAME"]})


if __name__ == "__main__":
    unittest.main()
