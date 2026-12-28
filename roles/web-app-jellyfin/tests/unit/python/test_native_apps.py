# covers: roles/web-app-jellyfin/vars/main.yml roles/web-app-jellyfin/meta/** plugins/filter/** plugins/lookup/**
from __future__ import annotations

import itertools
import re
import unittest
import unittest.mock as mock

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader, lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_DIR_META_ADDONS,
    ROLE_FILE_META_RBAC,
    ROLE_FILE_VARS_MAIN,
)

APPLICATION = "web-app-jellyfin"
ROLE = PROJECT_ROOT / "roles" / APPLICATION
LDAP_ADDON = ROLE / ROLE_DIR_META_ADDONS / "ldap-authentication.yml"
EVERYBODY = "(objectclass=inetOrgPerson)"
GROUP = "native-app-user"
ROLES_DN = "ou=roles,dc=example,dc=test"

filter_loader.add_directory(str(PROJECT_ROOT / "plugins" / "filter"))


class _Config(LookupBase):
    def __init__(self, values):
        super().__init__()
        self._values = values

    def run(self, terms, variables=None, **kwargs):
        application_id, path = terms
        if application_id != APPLICATION:
            raise AssertionError(f"read {application_id}, not {APPLICATION}")
        return [self._values[path]]


def _trusted(path):
    return DataLoader().load_from_file(str(path), trusted_as_template=True)


def _switches(ldap, sso, native_apps, pinned=False):
    """
    Args:
        ldap: whether the deployment runs the directory.
        sso: whether the deployment runs single sign-on.
        native_apps: whether the native apps are switched on.
        pinned: whether the inventory sets the directory addon to true itself.

    Returns:
        Whether the plugin is installed and whether the native apps may use it.
    """
    values = {
        "services.ldap.enabled": ldap,
        "services.sso.enabled": sso,
        "services.jellyfin.native_apps.enabled": native_apps,
    }
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        return _Config(values) if name == "config" else real_get(name, *args, **kwargs)

    declared = _trusted(ROLE / ROLE_FILE_VARS_MAIN)
    templar = Templar(loader=DataLoader(), variables=declared)
    with mock.patch.object(lookup_loader, "get", side_effect=get):
        values["addons.ldap-authentication.enabled"] = pinned or templar.template(
            _trusted(LDAP_ADDON)["enabled"]
        )
        return tuple(
            templar.template(declared[name])
            for name in ("JELLYFIN_LDAP_PLUGIN_ENABLED", "JELLYFIN_NATIVE_APPS_OPEN")
        )


def _filter(name, sso, roles_dn):
    declared = _trusted(ROLE / ROLE_FILE_VARS_MAIN)
    variables = {
        **declared,
        "JELLYFIN_SSO_ENABLED": sso,
        "LDAP": {
            "DN": {"OU": {"ROLES": roles_dn}},
            "FILTERS": {"USERS": {"ALL": EVERYBODY}},
            "USER": {"ATTRIBUTES": {"MEMBER_OF": "memberOf"}},
        },
    }
    return Templar(loader=DataLoader(), variables=variables).template(declared[name])


class TestDirectoryPlugin(unittest.TestCase):
    def test_the_directory_answers_beside_sso_only_with_the_native_apps_on(
        self,
    ) -> None:
        for ldap, sso, native_apps in itertools.product((True, False), repeat=3):
            with self.subTest(ldap=ldap, sso=sso, native_apps=native_apps):
                self.assertEqual(
                    (ldap and (native_apps or not sso), ldap and native_apps and sso),
                    _switches(ldap, sso, native_apps),
                )

    def test_a_pinned_addon_opens_nothing_beside_sso_while_the_switch_is_off(
        self,
    ) -> None:
        self.assertEqual((False, False), _switches(True, True, False, pinned=True))
        self.assertEqual((True, True), _switches(True, True, True, pinned=True))


class TestDirectorySearchFilter(unittest.TestCase):
    def test_beside_sso_only_members_of_the_app_group_match(self) -> None:
        self.assertEqual(
            f"(&{EVERYBODY}(memberOf=cn={APPLICATION}-{GROUP},{ROLES_DN}))",
            _filter("JELLYFIN_LDAP_SEARCH_FILTER", True, ROLES_DN),
        )

    def test_without_sso_every_directory_user_matches(self) -> None:
        self.assertEqual(
            EVERYBODY, _filter("JELLYFIN_LDAP_SEARCH_FILTER", False, ROLES_DN)
        )

    def test_the_group_of_the_filter_is_one_the_role_provisions(self) -> None:
        rbac = load_yaml_any(str(ROLE / ROLE_FILE_META_RBAC), default_if_missing={})
        search = _filter("JELLYFIN_LDAP_SEARCH_FILTER", True, ROLES_DN)
        group = re.search(r"=cn=([^,]+),", search)
        self.assertIn(group[1], {f"{APPLICATION}-{role}" for role in rbac["roles"]})

    def test_reserved_characters_of_the_group_dn_are_escaped(self) -> None:
        for name, role in (
            ("JELLYFIN_LDAP_NATIVE_APPS_FILTER", GROUP),
            ("JELLYFIN_LDAP_ADMIN_FILTER", "administrator"),
        ):
            with self.subTest(name=name):
                self.assertEqual(
                    rf"(memberOf=cn={APPLICATION}-{role},ou=r\2a\28x\29)",
                    _filter(name, True, "ou=r*(x)"),
                )


if __name__ == "__main__":
    unittest.main()
