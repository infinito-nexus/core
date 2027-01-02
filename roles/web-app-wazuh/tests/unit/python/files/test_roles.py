# covers: roles/web-app-wazuh/files/roles.yml
from __future__ import annotations

import fnmatch
import re
import unittest
from typing import Any

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLES = load_yaml_any(str(PROJECT_ROOT / "roles/web-app-wazuh/files/roles.yml"))
READS = {
    "read",
    "indices:admin/get",
    "indices:admin/mappings/get",
    "kibana_all_read",
    "cluster_composite_ops_ro",
}


def _parts(role: str, index: str) -> list[dict[str, Any]]:
    """
    Args:
        role: a role of the indexer.
        index: the name of an index.

    Returns:
        The parts of the role that name the index.
    """
    return [
        one
        for one in ROLES[role]["index_permissions"]
        if any(fnmatch.fnmatch(index, pattern) for pattern in one["index_patterns"])
    ]


def _masked(text: str, rule: list[str]) -> str:
    """
    Args:
        text: the value of a field.
        rule: a form between two slashes and what stands for it, in turns.
    """
    for form, instead in zip(rule[::2], rule[1::2], strict=True):
        text = re.sub(form[1:-1], re.sub(r"\$(\d)", r"\\\1", instead), text)
    return text


def _seen(role: str, index: str, document: dict[str, str]) -> dict[str, str]:
    """
    Args:
        role: a role of the indexer.
        index: the name of an index.
        document: its fields by their full name.

    Returns:
        What the role reads of it. An index two parts of a role name would show
        what one of them hides.
    """
    (named,) = _parts(role, index)
    part = {"fls": ["*"], "masked_fields": [], **named}
    masks = {
        name: rule for name, *rule in (one.split("::") for one in part["masked_fields"])
    }
    return {
        name: _masked(value, masks[name]) if name in masks else value
        for name, value in document.items()
        if any(fnmatch.fnmatch(name, one) for one in part["fls"])
    }


class TestTheRightsOfThePeopleOfWazuh(unittest.TestCase):
    def test_nobody_here_holds_a_right_that_changes_anything(self) -> None:
        for name, role in ROLES.items():
            granted = {
                *role["cluster_permissions"],
                *(
                    action
                    for part in ("index_permissions", "tenant_permissions")
                    for one in role[part]
                    for action in one["allowed_actions"]
                ),
            }
            with self.subTest(role=name):
                self.assertEqual(set(), granted - READS)

    def test_an_auditor_reads_a_finding_without_address_name_and_line(self) -> None:
        line = "Failed password for bob from 203.0.113.77 port 22"
        for address, shown in {
            "203.0.113.77": "203.0.113.x",
            "2001:db8:1:2::/64": "2001:db8:x/64",
            "fe80::1": "fe80::x",
        }.items():
            document = {
                "@timestamp": "2026-12-31T00:00:00Z",
                "client.address": address,
                "event.action": "sign-in",
                "event.original": line,
                "event.reason": line,
                "message": line,
                "service.name": "web-app-example",
                "source.address": address,
                "source.ip": address,
                "url.original": f"/?from={address}",
                "user.name": "bob",
                "wazuh.agent.host.hostname": "node-1",
                "wazuh.rule.id": "5710",
                "wazuh.rule.tags": "bob",
                "wazuh.rule.title": "bob failed to sign in",
            }
            for index in ("wazuh-events-v5-other", "wazuh-findings-v5-other"):
                with self.subTest(address=address, index=index):
                    self.assertEqual(
                        {
                            "@timestamp": "2026-12-31T00:00:00Z",
                            "event.action": "sign-in",
                            "service.name": "web-app-example",
                            "source.address": shown,
                            "wazuh.agent.host.hostname": "node-1",
                            "wazuh.rule.id": "5710",
                        },
                        _seen("readonly_auditor", index, document),
                    )
                    self.assertEqual(
                        document, _seen("security_analyst", index, document)
                    )

    def test_an_auditor_reads_no_line_of_version_4_and_no_account_of_a_host(
        self,
    ) -> None:
        old = {
            "full_log": "a line",
            "data.srcip": "203.0.113.77",
            "rule.description": "bob failed to sign in",
            "rule.id": "5710",
        }
        self.assertEqual(
            {"rule.id": "5710"},
            _seen("readonly_auditor", "wazuh-alerts-4.x-2026.12.01", old),
        )
        for index in (
            "wazuh-active-responses",
            "wazuh-events-raw-v5",
            "wazuh-states-fim-files",
            "wazuh-states-inventory-ports",
            "wazuh-states-inventory-processes",
            "wazuh-states-inventory-users",
            "security-auditlogs",
        ):
            with self.subTest(index=index):
                self.assertEqual([], _parts("readonly_auditor", index))


if __name__ == "__main__":
    unittest.main()
