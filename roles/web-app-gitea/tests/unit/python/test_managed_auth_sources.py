from __future__ import annotations

import copy
import re
import unittest
from importlib.util import module_from_spec, spec_from_file_location

from ansible.errors import AnsibleFilterError
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.applications.forms import iter_fields, locks
from utils.roles.mapping import (
    ROLE_FILE_META_FORMS,
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles" / "web-app-gitea"
FORMS = ROLE / ROLE_FILE_META_FORMS
SERVICES = ROLE / ROLE_FILE_META_SERVICES
VARS = ROLE / ROLE_FILE_VARS_MAIN
LDAP_SETUP = ROLE / "tasks" / "setup" / "ldap.yml"
SQL = ROLE / "files" / "sql" / "login-source-settings.sql"
FILTER = ROLE / "filter_plugins" / "gitea_auth_source_held.py"
ARGS = {
    "ldap_source": ("GITEA_LDAP_AUTH_ARGS", "GITEA_LDAP_SOURCE"),
    "oauth_source": ("GITEA_OIDC_AUTH_ARGS", "GITEA_OAUTH_SOURCE"),
}
NAMES = {
    "GITEA_LDAP_SOURCE_NAME": "ldap",
    "GITEA_OIDC_SOURCE_NAME": "oauth",
}
APPLICATION_ID = "web-app-gitea"
LDAP_ROW = [
    "3",
    "2",
    "LDAP",
    "1",
    "ldap",
    "389",
    "0",
    "cn=admin,dc=example,dc=org",
    "ou=users,dc=example,dc=org",
    "(&(objectClass=inetOrgPerson)(uid=%s))",
    "(memberOf=cn=web-app-gitea-administrator,ou=roles,dc=example,dc=org)",
    "(memberOf=cn=web-app-gitea-restricted,ou=roles,dc=example,dc=org)",
    "uid",
    "givenName",
    "sn",
    "mail",
    "sshPublicKey",
    "jpegPhoto",
    "NULL",
    "NULL",
    "NULL",
    "NULL",
    "NULL",
    "NULL",
    "NULL",
]
OAUTH_ROW = [
    "4",
    "6",
    "SSO Login",
    "0",
    *["NULL"] * 14,
    "openidConnect",
    "gitea",
    "https://auth.example.org/realms/main/.well-known/openid-configuration",
    '["openid profile email groups"]',
    "groups",
    "/roles/web-app-gitea/administrator",
    "/roles/web-app-gitea/restricted",
]


def _filter():
    spec = spec_from_file_location("gitea_auth_source_held", FILTER)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.gitea_auth_source_held


def _render_name(template: str, services: dict) -> str:
    """Render a source-name var against ``services`` as its role's config.

    Args:
        template: the var's value in vars/main.yml.
        services: the role's meta/services.yml, possibly overridden.

    Returns:
        The source name the deploy hands to ``gitea admin auth``.
    """

    def lookup(kind: str, application_id: str, path: str):
        if (kind, application_id) != ("config", APPLICATION_ID):
            raise AssertionError(f"unexpected lookup {kind} {application_id}")
        node = {"services": services}
        for part in path.split("."):
            node = node[part]
        return node

    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.globals["lookup"] = lookup
    return env.from_string(template).render(application_id=APPLICATION_ID)


def _renamed(kind: str, name: str) -> dict:
    services = copy.deepcopy(load_yaml_any(str(SERVICES)))
    services["gitea"]["auth"][kind]["names"] = [name]
    return services


class TestEveryWrittenSettingComesFromItsForm(unittest.TestCase):
    def test_the_cli_arguments_write_exactly_the_declared_fields(self) -> None:
        forms = load_yaml_any(str(FORMS))
        role_vars = load_yaml_str(read_text(str(VARS)))
        for form, (args, sink) in ARGS.items():
            with self.subTest(form=form):
                written = {
                    field
                    for arg in role_vars[args]
                    for field in re.findall(rf"\b{sink}\.(\w+)", arg)
                }
                declared = {
                    field for name, field, _ in iter_fields(forms) if name == form
                }
                self.assertEqual(declared, written)

    def test_the_record_names_the_source_the_deploy_creates(self) -> None:
        services = load_yaml_any(str(SERVICES))
        role_vars = load_yaml_str(read_text(str(VARS)))
        for var, kind in NAMES.items():
            with self.subTest(var=var):
                self.assertEqual(
                    [_render_name(role_vars[var], services)],
                    services["gitea"]["auth"][kind]["names"],
                )

    def test_a_renamed_oauth_record_renames_the_source_the_deploy_creates(
        self,
    ) -> None:
        role_vars = load_yaml_str(read_text(str(VARS)))
        self.assertEqual(
            "Renamed",
            _render_name(
                role_vars["GITEA_OIDC_SOURCE_NAME"], _renamed("oauth", "Renamed")
            ),
        )

    def test_negative_control_a_literal_oauth_name_misses_the_rename(self) -> None:
        self.assertNotEqual(
            "Renamed", _render_name("SSO Login", _renamed("oauth", "Renamed"))
        )


class TestTheRendererLocksOnlyTheDeploymentsSources(unittest.TestCase):
    def test_each_form_locks_its_fields_on_the_source_the_deploy_created(self) -> None:
        forms = load_yaml_any(str(FORMS))
        services = load_yaml_any(str(SERVICES))
        services["ldap"]["enabled"] = True
        services["gitea"]["login"]["method"]["sso"]["enabled"] = True
        entries = locks("web-app-gitea", forms, {"services": services}, {}, {})
        records = {tuple(entry["record"]["values"]) for entry in entries}
        self.assertEqual({("LDAP",), ("SSO Login",)}, records)
        self.assertEqual(
            sum(1 for _ in iter_fields(forms)),
            len(entries),
        )


class TestTheDriftReadsWhatGiteaStores(unittest.TestCase):
    def test_the_ldap_source_reads_back_in_the_form_the_deploy_writes(self) -> None:
        held = _filter()([OAUTH_ROW, LDAP_ROW], "ldap_source", "3")
        self.assertEqual(389, held["port"])
        self.assertEqual("unencrypted", held["security_protocol"])
        self.assertIs(True, held["is_sync_enabled"])
        self.assertEqual("ldap", held["host"])
        self.assertEqual(15, len(held))

    def test_only_the_ldap_source_the_deploy_keeps_is_read(self) -> None:
        self.assertEqual({}, _filter()([LDAP_ROW], "ldap_source", "5"))

    def test_the_first_oauth2_source_reads_its_scopes_as_one_string(self) -> None:
        held = _filter()([LDAP_ROW, OAUTH_ROW], "oauth_source", "")
        self.assertEqual("openid profile email groups", held["oauth2_scopes"])
        self.assertEqual("openidConnect", held["oauth2_provider"])
        self.assertEqual(7, len(held))

    def test_a_null_column_is_not_read(self) -> None:
        row = list(LDAP_ROW)
        row[17] = "NULL"
        self.assertNotIn("attribute_avatar", _filter()([row], "ldap_source", "3"))

    def test_an_unknown_form_fails(self) -> None:
        with self.assertRaises(AnsibleFilterError):
            _filter()([LDAP_ROW], "profile", "3")

    def test_the_query_selects_one_column_per_filter_column(self) -> None:
        spec = spec_from_file_location("gitea_auth_source_held", FILTER)
        module = module_from_spec(spec)
        spec.loader.exec_module(module)
        select = read_text(str(SQL)).split("FROM", 1)[0]
        self.assertEqual(
            len(module.COLUMNS),
            len([line for line in select.splitlines() if line.strip()]),
        )
        self.assertNotRegex(read_text(str(SQL)), r"BindPassword|ClientSecret")


if __name__ == "__main__":
    unittest.main()
