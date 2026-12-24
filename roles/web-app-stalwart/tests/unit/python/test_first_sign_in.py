# covers: roles/web-app-stalwart/** roles/web-app-stalwart/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/**
from __future__ import annotations

import json
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar
from jinja2 import StrictUndefined
from jinja2.nativetypes import NativeEnvironment

from plugins.filter.rbac.members import rbac_members
from plugins.filter.rbac_catalogue import (
    rbac_access_catalogue,
    rbac_requestable_app_ids,
)
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={})
TASKS = {
    task["name"]: task
    for task in load_yaml_any(
        str(ROLE / "tasks" / "06_oidc.yml"), default_if_missing=[]
    )
}
JMAP_CHECK = next(
    task
    for task in load_yaml_any(
        str(ROLE / "tasks" / "jmap_call.yml"), default_if_missing=[]
    )
    if "ansible.builtin.assert" in task
)
CREATE_GROUPS = "📁 Create the role groups a first sign-in would create"
GROUP_CHECK = "✅ Ensure Stalwart created or already holds every role group"
GROUPS = [
    "/roles/web-app-stalwart/administrator",
    "/roles/web-app-wordpress/blog.example/editor",
]
APPLICATIONS = {
    "web-app-stalwart": {"rbac": {"roles": {"bot": {}}}},
    "web-app-matomo": {"rbac": {"roles": {"analyst": {}}}},
    "web-app-wordpress": {
        "rbac": {
            "tenancy": {"axis": "domain"},
            "roles": {"editor": {}, "network-administrator": {"scope": "global"}},
        },
        "domains": {"canonical": ["blog.example", "shop.example"]},
    },
    "web-app-nextcloud": {},
}
DEPLOYED = ["web-app-stalwart", "web-app-matomo", "web-app-wordpress", "all"]


def _role_groups(user: dict) -> list[str]:
    environment = NativeEnvironment(undefined=StrictUndefined)
    environment.filters.update(
        rbac_access_catalogue=rbac_access_catalogue,
        rbac_members=rbac_members,
        rbac_requestable_app_ids=rbac_requestable_app_ids,
    )
    environment.globals["lookup"] = {
        "applications": APPLICATIONS,
        "deployment": {"groups": DEPLOYED},
    }.__getitem__
    return environment.from_string(VARS["STALWART_ROLE_GROUPS"]).render(
        RBAC={"GROUP": {"NAME": "roles"}}, STALWART_USERS={"a": user}
    )


def _render(template: str, **variables):
    loader = DataLoader()
    loader.set_basedir(str(ROLE))
    return Templar(loader=loader, variables=variables).template(
        _trust_as_template(template)
    )


def _call(name: str, **variables) -> list:
    body = json.loads(_render(TASKS[name]["vars"]["stalwart_jmap_body"], **variables))
    return body["methodCalls"][0]


def _conflict(object_type: str) -> dict:
    return {
        "type": "primaryKeyViolation",
        "objectId": {"object": object_type, "id": "x"},
    }


def _group_request() -> list:
    return _call(CREATE_GROUPS, STALWART_ROLE_GROUPS=GROUPS, stalwart_domain_id="d1")


def _deploy_failures(refusals: dict[str, dict]) -> list[str]:
    """
    Args:
        refusals: Stalwart's refusal by the name of the role group.

    Returns:
        The messages the deploy stops with, none when it goes on.
    """
    refused = {
        key: refusals[group["name"]]
        for key, group in _group_request()[1]["create"].items()
        if group["name"] in refusals
    }
    context = TASKS[CREATE_GROUPS]["vars"] | {
        "STALWART_ROLE_GROUPS": GROUPS,
        "stalwart_jmap": {
            "methodResponses": [
                ["x:Account/set", {"notCreated": refused or None}, "c0"]
            ]
        },
    }
    failures = []
    for check in (JMAP_CHECK, TASKS[GROUP_CHECK]):
        found = {name: _render(raw, **context) for name, raw in check["vars"].items()}
        module = check["ansible.builtin.assert"]
        conditions = module["that"]
        if isinstance(conditions, str):
            conditions = [conditions]
        if not all(_render(f"{{{{ {c} }}}}", **context, **found) for c in conditions):
            failures.append(_render(module["fail_msg"], **context, **found))
    return failures


class TestRoleGroups(unittest.TestCase):
    def test_an_administrator_brings_the_group_of_every_deployed_application(self):
        self.assertEqual(
            sorted(_role_groups({"username": "a", "roles": ["administrator"]})),
            [
                "/roles/web-app-matomo/administrator",
                "/roles/web-app-stalwart/administrator",
                "/roles/web-app-wordpress/blog.example/administrator",
                "/roles/web-app-wordpress/shop.example/administrator",
            ],
        )

    def test_a_role_on_one_application_brings_only_the_groups_it_grants(self):
        granted = {"web-app-wordpress": ["editor", "network-administrator"]}
        self.assertEqual(
            _role_groups({"username": "a", "application_roles": granted}),
            [
                "/roles/web-app-wordpress/blog.example/editor",
                "/roles/web-app-wordpress/shop.example/editor",
                "/roles/web-app-wordpress/network-administrator",
            ],
        )

    def test_an_account_without_a_role_brings_no_group(self):
        self.assertEqual(_role_groups({"username": "a", "roles": []}), [])

    def test_a_bot_that_never_signs_in_brings_no_group(self):
        self.assertEqual(_role_groups({"username": "a", "roles": ["bot"]}), [])


class TestRoleGroupCreation(unittest.TestCase):
    def test_every_role_group_is_created_as_the_first_sign_in_would(self):
        method, arguments, _ = _group_request()
        self.assertEqual(method, "x:Account/set")
        self.assertEqual(
            list(arguments["create"].values()),
            [{"@type": "Group", "name": name, "domainId": "d1"} for name in GROUPS],
        )

    def test_a_first_deploy_without_a_refusal_passes(self):
        self.assertEqual(_deploy_failures({}), [])

    def test_a_second_deploy_passes_with_the_groups_stalwart_already_holds(self):
        held = dict.fromkeys(GROUPS, _conflict("Account"))
        self.assertEqual(_deploy_failures(held), [])

    def test_a_refused_group_stops_the_deploy_with_its_name(self):
        refusal = {"type": "invalidProperties", "properties": ["name"]}
        (message,) = _deploy_failures({GROUPS[1]: refusal})
        self.assertIn(GROUPS[1], message)
        self.assertNotIn(GROUPS[0], message)

    def test_a_group_name_held_by_a_mailing_list_stops_the_deploy(self):
        (message,) = _deploy_failures({GROUPS[0]: _conflict("MailingList")})
        self.assertIn(GROUPS[0], message)


class TestNegativeAddressCache(unittest.TestCase):
    def test_an_unknown_address_is_forgotten_within_about_a_second(self):
        method, arguments, _ = _call(
            "⏱️ Keep a first sign-in from locking its account out",
            STALWART_CACHE_SETTINGS=VARS["STALWART_CACHE_SETTINGS"],
        )
        self.assertEqual(method, "x:Cache/set")
        lifetime = arguments["update"]["singleton"]["negativeTtl"]
        self.assertGreater(lifetime, 0)
        self.assertLess(lifetime, 1000)


if __name__ == "__main__":
    unittest.main()
