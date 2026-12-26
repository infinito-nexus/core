from __future__ import annotations

import importlib.util
import sys
import types
import unittest
from functools import cache
from unittest.mock import patch

from ansible.errors import AnsibleError
from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader, lookup_loader
from ansible.template import Templar

from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

APPLICATION = "svc-db-openldap"
ROLE = PROJECT_ROOT / "roles" / APPLICATION
CORE = "00_core.yml"
IMPORT = "_ldifs_creation.yml"
REPAIR = "07_platform_administrator.yml"
TEMPLATE = ROLE / "templates/ldif/groups/01_rbac_roles.ldif.j2"
DEPLOYED = [APPLICATION, "web-app-keycloak", "web-app-zammad"]
HOST = "server.example"
SUFFIX = "dc=infinito,dc=example"
ZAMMAD_ADMINISTRATORS = f"cn=web-app-zammad-administrator,ou=roles,{SUFFIX}"
KEYCLOAK_ADMINISTRATORS = f"cn=web-app-keycloak-administrator,ou=roles,{SUFFIX}"
SYSTEM_ADMINISTRATOR = f"uid=administrator,ou=users,{SUFFIX}"
PLATFORM_ADMINISTRATOR = f"uid=platformadmin,ou=users,{SUFFIX}"
ADDED_BY_HAND = f"uid=alice,ou=users,{SUFFIX}"
OWN_HOME = "/home/platform_administrator"


class _NoSuchObjectError(Exception):
    pass


def _ldap_library() -> dict[str, types.ModuleType]:
    library = types.ModuleType("ldap")
    library.SCOPE_BASE = 0
    library.MOD_ADD = 0
    library.NO_SUCH_OBJECT = _NoSuchObjectError
    library.modlist = types.ModuleType("ldap.modlist")
    library.filter = types.ModuleType("ldap.filter")
    library.filter.escape_filter_chars = str
    return {
        "ldap": library,
        "ldap.modlist": library.modlist,
        "ldap.filter": library.filter,
    }


def _ldap_entries() -> types.ModuleType:
    spec = importlib.util.spec_from_file_location(
        "ldap_entries_under_test", str(PROJECT_ROOT / "library/ldap_entries.py")
    )
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, _ldap_library()):
        spec.loader.exec_module(module)
    return module


MODULE = _ldap_entries()


class _DirectoryStandIn:
    def __init__(
        self, members_by_group: dict[str, list[str]], account_home: str
    ) -> None:
        self.members = members_by_group
        self.account = {
            "uid": ["platformadmin"],
            "objectClass": ["person", "inetOrgPerson", "posixAccount"],
            "homeDirectory": [account_home],
        }
        self.written: list[str] = []

    def ldap_search(
        self, base: str, scope: str, query: str, attributes: list[str]
    ) -> list[dict]:
        """Args:
            base: DN the search starts at.
            scope: `base` for that entry alone, `onelevel` for its children.
            query: `(name=value)` or `(name=*)`.
            attributes: names of the attributes a result carries.

        Returns:
            The results as community.general.ldap_search registers them.
        """
        name, _, value = query.strip("()").partition("=")
        entries = {
            PLATFORM_ADMINISTRATOR: self.account,
            **{dn: {"member": members} for dn, members in self.members.items()},
        }
        return [
            {"dn": dn, **{key: entry[key] for key in attributes if key in entry}}
            for dn, entry in entries.items()
            if {"base": dn, "onelevel": dn.partition(",")[2]}[scope] == base
            and name in entry
            and value in ("*", *entry[name])
        ]

    def search_s(self, dn, scope, filterstr):
        if dn not in self.members:
            raise _NoSuchObjectError(dn)
        wanted = filterstr.removeprefix("(member=").removesuffix(")")
        return [(dn, {})] if wanted in self.members[dn] else []

    def modify_s(self, dn, changes):
        self.written.append(dn)
        for _operation, _attribute, values in changes:
            self.members[dn].extend(value.decode() for value in values)

    def ldapadd_continue(self, ldif: str) -> None:
        dn = ""
        for line in ldif.splitlines():
            name, _, value = line.partition(": ")
            if name == "dn":
                dn = "" if value in self.members else value
                if dn:
                    self.members[dn] = []
                    self.written.append(dn)
            elif name == "member" and dn:
                self.members[dn].append(value)


@cache
def _variables() -> dict:
    lookup_loader.add_directory(str(PROJECT_ROOT / "plugins/lookup"))
    filter_loader.add_directory(str(ROLE / "filter_plugins"))
    loader = DataLoader()
    variables: dict = {}
    for path in (
        *sorted((PROJECT_ROOT / "group_vars/all").glob("*.yml")),
        ROLE / ROLE_FILE_VARS_MAIN,
    ):
        variables.update(loader.load_from_file(str(path), trusted_as_template=True))
    variables.update(
        {
            "DOMAIN_PRIMARY": "infinito.example",
            "RESOURCE_HOST_CPUS_OVERRIDE": 4,
            "RESOURCE_HOST_MEM_MB_OVERRIDE": 8192,
            "ansible_become_password": "become-value",
            "applications": {},
            "group_names": DEPLOYED,
            "groups": {name: [HOST] for name in DEPLOYED},
            "inventory_hostname": HOST,
            "playbook_dir": str(PROJECT_ROOT),
            "users": {},
        }
    )
    return variables


def _render(template: str, variables: dict):
    return Templar(loader=DataLoader(), variables=variables).template(
        _trust_as_template(template)
    )


def _included(task: dict) -> str:
    include = task.get("include_tasks", "")
    return include["file"] if isinstance(include, dict) else include


def _repair(directory: _DirectoryStandIn) -> None:
    variables = dict(_variables())
    for task in load_yaml_any(str(ROLE / "tasks" / REPAIR)):
        if "community.general.ldap_search" in task:
            search = task["community.general.ldap_search"]
            variables[task["register"]] = {
                "results": directory.ldap_search(
                    _render(search["dn"], variables),
                    search["scope"],
                    _render(search["filter"], variables),
                    [_render(name, variables) for name in search["attrs"]],
                )
            }
            continue
        arguments = task["ldap_entries"]
        for entry in _render(arguments["entries"], variables):
            MODULE.apply(
                directory, arguments["state"], entry["dn"], entry["attributes"], False
            )


def _flat(tasks: list[dict]) -> list[dict]:
    return [
        inner
        for task in tasks
        for inner in (_flat(task["block"]) if "block" in task else [task])
    ]


def _deploy(directory: _DirectoryStandIn) -> None:
    notified = False
    for task in _flat(load_yaml_any(str(ROLE / "tasks" / CORE))):
        if _included(task) == IMPORT and task["loop"] == ["groups"]:
            notified = True
        elif task.get("meta") == "flush_handlers" and notified:
            directory.ldapadd_continue(_render(read_text(str(TEMPLATE)), _variables()))
            notified = False
        elif _included(task) == REPAIR:
            _repair(directory)


def _fresh_members() -> dict[str, list[str]]:
    directory = _DirectoryStandIn({}, OWN_HOME)
    directory.ldapadd_continue(_render(read_text(str(TEMPLATE)), _variables()))
    return directory.members


def _release_without_platform_administrator(account_home: str) -> _DirectoryStandIn:
    return _DirectoryStandIn(
        {
            dn: [member for member in members if member != PLATFORM_ADMINISTRATOR]
            for dn, members in _fresh_members().items()
        },
        account_home,
    )


class TestPlatformAdministratorMembership(unittest.TestCase):
    def test_an_upgrade_leads_to_the_groups_of_a_fresh_installation(self) -> None:
        directory = _release_without_platform_administrator(OWN_HOME)
        _deploy(directory)
        expected = _fresh_members()
        self.assertIn(PLATFORM_ADMINISTRATOR, expected[ZAMMAD_ADMINISTRATORS])
        self.assertEqual(
            {dn: sorted(members) for dn, members in directory.members.items()},
            {dn: sorted(members) for dn, members in expected.items()},
        )

    def test_a_stranger_at_that_login_joins_no_old_and_no_new_group(self) -> None:
        older = _release_without_platform_administrator("/home/mallory").members
        without_zammad = {
            dn: members for dn, members in older.items() if dn != ZAMMAD_ADMINISTRATORS
        }
        directories = {
            "every group is old": older,
            "one group is new": without_zammad,
            "every group is new": {},
        }
        for name, members in directories.items():
            directory = _DirectoryStandIn(members, "/home/mallory")
            with self.subTest(name):
                with self.assertRaises(AnsibleError) as ctx:
                    _deploy(directory)
                self.assertIn(PLATFORM_ADMINISTRATOR, str(ctx.exception))
                self.assertEqual(directory.written, [])

    def test_nobody_else_gains_or_loses_a_membership(self) -> None:
        directory = _release_without_platform_administrator(OWN_HOME)
        directory.members[ZAMMAD_ADMINISTRATORS] = [ADDED_BY_HAND]
        _deploy(directory)
        self.assertEqual(
            directory.members[ZAMMAD_ADMINISTRATORS],
            [ADDED_BY_HAND, PLATFORM_ADMINISTRATOR],
        )
        self.assertEqual(
            directory.members[KEYCLOAK_ADMINISTRATORS],
            [SYSTEM_ADMINISTRATOR, PLATFORM_ADMINISTRATOR],
        )

    def test_a_second_deploy_writes_nothing(self) -> None:
        directory = _release_without_platform_administrator(OWN_HOME)
        _deploy(directory)
        directory.written.clear()
        _deploy(directory)
        self.assertEqual(directory.written, [])


if __name__ == "__main__":
    unittest.main()
