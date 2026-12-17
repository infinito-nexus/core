# covers: roles/web-app-openbao/** tests/unit/*/roles/web-app-openbao/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-keycloak/vars/main.yml roles/web-app-semaphore/vars/main.yml
from __future__ import annotations

import unittest

from .._policy_support import (
    INVITE_METADATA,
    effective,
    parse,
    planted,
    render,
    template_source,
)

STORE_GRANTS = {
    "tenant/data/ws-*": {"create", "update"},
    "tenant/metadata/ws-*": {"read", "delete"},
    "tenant/data/platform/llm/*": {"create", "update", "delete"},
    "tenant/metadata/platform/llm/*": {"delete"},
    "tenant/destroy/+/llm/*": {"update"},
    "platform/data/store/*": {"read"},
    "platform/data/store/workspace-keys/*": {"create", "read", "update"},
    "platform/metadata/store/workspace-keys/*": {"delete"},
    "platform/data/store/hostkeys/*": {"create", "read", "update", "delete"},
    "platform/metadata/store/hostkeys/*": {"create", "read", "update", "delete"},
    "platform/metadata/store/hostkeys/+/": {"list"},
    "platform/metadata/store/hostkeys/+/+/": {"list"},
    "platform/data/store/invites/*": {"create", "update"},
    "platform/metadata/store/invites/*": {"delete"},
    "auth/approle/role/store/secret-id": {"update"},
    "auth/approle/role/store/secret-id-accessor/destroy": {"update"},
    "auth/approle/role/store/secret-id/lookup": {"update"},
    "auth/token/revoke-self": {"update"},
}
FOREIGN_METADATA = (
    "platform/metadata/store/semaphore",
    "platform/metadata/store/gitea",
    "platform/metadata/store/other/x",
    "platform/metadata/store/directory/ws-0a",
    "platform/metadata/store/invites",
    "platform/metadata/provision/hetzner",
    "platform/metadata/provision/transit/ws-0a",
    "platform/metadata/export/owners/ws-0a",
    "platform/metadata/export/s3",
    "infinito/metadata/x",
)
STORE_PROBES = {
    "tenant/data/ws-0a/x": {"create", "update"},
    "tenant/data/ws-0a-provision/dns": {"create", "update"},
    "tenant/metadata/ws-0a/x": {"read", "delete"},
    "tenant/metadata/ws-0a/ssh": {"read", "delete"},
    "tenant/data/ws-0a/ssh": {"create", "update"},
    "tenant/metadata/": set(),
    "tenant/data/platform/llm/openai": {"create", "update", "delete"},
    "tenant/metadata/platform/llm/openai": {"delete"},
    "tenant/metadata/platform/llm/": {"delete"},
    "tenant/destroy/platform/llm/openai": {"update"},
    "tenant/destroy/ws-0a/llm/openai": {"update"},
    "tenant/destroy/ws-0a/ssh": set(),
    "tenant/data/platform/other": set(),
    "tenant/metadata/platform/": set(),
    "platform/data/store/workspace-keys/ws-0a": {"create", "read", "update"},
    "platform/metadata/store/workspace-keys/ws-0a": {"delete"},
    "platform/metadata/store/workspace-keys/": {"delete"},
    "platform/data/store/semaphore": {"read"},
    "platform/data/store/gitea": {"read"},
    "platform/data/store/directory/ws-0a": {"read"},
    "platform/data/store/other/x": {"read"},
    "platform/data/store/hostkeys/ws-0a/host.example/22": {
        "create",
        "read",
        "update",
        "delete",
    },
    "platform/metadata/store/hostkeys/ws-0a/host.example/22": {
        "create",
        "read",
        "update",
        "delete",
    },
    "platform/metadata/store/hostkeys/": {"create", "read", "update", "delete"},
    "platform/metadata/store/hostkeys/ws-0a/": {"list"},
    "platform/metadata/store/hostkeys/ws-0a/host.example/": {"list"},
    "platform/metadata/store/invites/ws-0a/3f2a": {"delete"},
    "platform/data/store/invites/ws-0a/3f2a": {"create", "update"},
    "platform/metadata/store/semaphore": set(),
    "platform/metadata/store/other/x": set(),
    "platform/data/provision/hetzner": set(),
    "platform/data/export/s3": set(),
    "auth/approle/role/store/secret-id": {"update"},
    "auth/approle/role/store/secret-id-accessor/destroy": {"update"},
    "auth/approle/role/store/secret-id/lookup": {"update"},
    "auth/approle/role/store/custom-secret-id": set(),
    "auth/approle/role/ansible/secret-id/lookup": set(),
    "auth/approle/role/ansible/secret-id": set(),
    "auth/jwt/role/ws-0a": set(),
    "auth/jwt/login": set(),
    "transit/keys/ws-0a-provision": set(),
    "transit/keys/ws-0a-provision/config": set(),
    "transit/datakey/plaintext/ws-0a-provision": set(),
    "sys/policies/acl/x": set(),
    "infinito/data/x": set(),
}


def store_findings(grants: dict[str, set[str]]) -> list[str]:
    findings = [
        f"{pattern}: {sorted(grants.get(pattern, set()))} != {sorted(expected)}"
        for pattern, expected in STORE_GRANTS.items()
        if grants.get(pattern) != expected
    ]
    findings.extend(
        f"{pattern}: not a path of decision 6"
        for pattern in grants
        if pattern not in STORE_GRANTS
    )
    findings.extend(
        f"{path}: {sorted(effective(grants, path))} != {sorted(expected)}"
        for path, expected in STORE_PROBES.items()
        if effective(grants, path) != expected
    )
    findings.extend(
        f"{pattern}: grants list"
        for pattern, caps in grants.items()
        if "list" in caps and "list" not in STORE_GRANTS.get(pattern, set())
    )
    return findings


class TestTheStorePolicy(unittest.TestCase):
    def test_the_store_policy_holds_exactly_its_paths(self) -> None:
        self.assertEqual(store_findings(parse(render("store"))), [])

    def test_control_list_on_the_tenant_metadata_fails(self) -> None:
        grants = planted(
            "store", 'path "tenant/metadata/*" {\n  capabilities = ["list"]\n}'
        )
        self.assertNotEqual(store_findings(grants), [])

    def test_control_delete_on_transit_keys_fails(self) -> None:
        grants = planted(
            "store", 'path "transit/keys/*" {\n  capabilities = ["delete"]\n}'
        )
        self.assertNotEqual(store_findings(grants), [])

    def test_control_custom_secret_id_fails(self) -> None:
        grants = planted(
            "store",
            'path "auth/approle/role/store/custom-secret-id" {\n'
            '  capabilities = ["update"]\n}',
        )
        self.assertNotEqual(store_findings(grants), [])

    def test_control_list_on_the_host_keys_fails(self) -> None:
        source = template_source("store").replace(
            'metadata/store/hostkeys/*" {\n  capabilities = ["create", "read", "update", "delete"]',
            'metadata/store/hostkeys/*" {\n  capabilities = ["create", "read", "update", "delete", "list"]',
        )
        self.assertNotEqual(source, template_source("store"))
        self.assertNotEqual(store_findings(parse(render("store", source))), [])

    def test_control_create_on_an_unnamed_store_path_fails(self) -> None:
        for path in ("platform/data/store/directory/*", "platform/data/store/other/*"):
            with self.subTest(path=path):
                grants = planted(
                    "store", f'path "{path}" {{\n  capabilities = ["create"]\n}}'
                )
                self.assertNotEqual(store_findings(grants), [])

    def test_the_store_reads_nothing_it_writes_below_tenant(self) -> None:
        grants = parse(render("store"))
        for path in (
            "tenant/data/ws-0a/x",
            "tenant/data/ws-0a/ssh",
            "tenant/data/ws-0a-provision/dns",
        ):
            with self.subTest(path=path):
                self.assertNotIn("read", effective(grants, path))


def invite_findings(grants: dict[str, set[str]]) -> list[str]:
    findings = []
    if "delete" not in effective(grants, INVITE_METADATA):
        findings.append(f"{INVITE_METADATA}: the store cannot erase a staged invite")
    findings.extend(
        f"{path}: the store may delete it"
        for path in FOREIGN_METADATA
        if "delete" in effective(grants, path)
    )
    return findings


class TestTheStoreErasesStagedInvites(unittest.TestCase):
    def test_the_store_deletes_invite_metadata_and_no_other_platform_metadata(
        self,
    ) -> None:
        self.assertEqual(invite_findings(parse(render("store"))), [])

    def test_control_delete_on_all_store_metadata_fails(self) -> None:
        source = template_source("store").replace(
            "metadata/store/invites/*", "metadata/store/*"
        )
        self.assertNotEqual(source, template_source("store"))
        self.assertNotEqual(invite_findings(parse(render("store", source))), [])
        self.assertNotEqual(store_findings(parse(render("store", source))), [])

    def test_control_a_store_without_the_invite_grant_fails(self) -> None:
        source = template_source("store").replace(
            'path "{{ OPENBAO_PLATFORM_MOUNT }}/metadata/store/invites/*" {\n'
            '  capabilities = ["delete"]\n}\n',
            "",
        )
        self.assertNotEqual(source, template_source("store"))
        self.assertNotEqual(invite_findings(parse(render("store", source))), [])


if __name__ == "__main__":
    unittest.main()
