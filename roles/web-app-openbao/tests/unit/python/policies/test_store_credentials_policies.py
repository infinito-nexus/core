# covers: roles/web-app-openbao/** roles/web-app-openbao/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-keycloak/vars/main.yml roles/web-app-semaphore/vars/main.yml
from __future__ import annotations

import unittest

from .._policy_support import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    effective,
    parse,
    planted,
    render,
    template_source,
)

ROTATION_GRANTS = {
    "platform/data/store/semaphore": {"create", "update"},
    "platform/data/store/gitea": {"create", "update"},
}
ROTATION_PROBES = {
    "platform/data/store/semaphore/workspaces": set(),
    "platform/data/store/hostkeys/ws-0a/host.example/22": set(),
    "platform/data/store/invites/ws-0a/3f2a": set(),
    "platform/data/store/other": set(),
    "platform/metadata/store/semaphore": set(),
    "tenant/data/ws-0a/x": set(),
}


def rotation_findings(grants: dict[str, set[str]]) -> list[str]:
    findings = [] if grants == ROTATION_GRANTS else [f"grants {grants}"]
    findings.extend(
        f"{path}: {sorted(effective(grants, path))}"
        for path, expected in ROTATION_PROBES.items()
        if effective(grants, path) != expected
    )
    return findings


class TestTheStoreCredentialsPolicy(unittest.TestCase):
    def test_the_rotation_writes_exactly_the_two_store_entries(self) -> None:
        self.assertEqual(rotation_findings(parse(render("store-credentials"))), [])

    def test_control_a_wildcard_over_the_store_entries_fails(self) -> None:
        grants = planted(
            "store-credentials",
            'path "platform/data/store/*" {\n  capabilities = ["create", "update"]\n}',
        )
        self.assertNotEqual(rotation_findings(grants), [])

    def test_control_a_rotation_that_reads_its_entries_back_fails(self) -> None:
        source = template_source("store-credentials").replace(
            '["create", "update"]', '["create", "read", "update"]', 1
        )
        self.assertNotEqual(source, template_source("store-credentials"))
        self.assertNotEqual(
            rotation_findings(parse(render("store-credentials", source))), []
        )

    def test_the_store_reads_both_entries(self) -> None:
        grants = parse(render("store"))
        for path in ROTATION_GRANTS:
            with self.subTest(path=path):
                self.assertEqual(effective(grants, path), {"read"})


SEED_METADATA = {
    "platform/metadata/store/semaphore": {"read"},
    "platform/metadata/store/gitea": {"read"},
}
SEED_PROBES = {
    "platform/data/store/semaphore": set(),
    "platform/data/store/gitea": set(),
    "platform/metadata/store/semaphore/workspaces": set(),
    "platform/metadata/store/hostkeys/ws-0a/host.example/22": set(),
    "platform/metadata/store/invites/ws-0a/3f2a": set(),
    "platform/metadata/store/other": set(),
    "platform/metadata/store/": set(),
}


def seed_findings(grants: dict[str, set[str]]) -> list[str]:
    """Args:
        grants: the capabilities of the ansible-admin policy per path pattern.

    Returns:
        Every grant on a metadata path below ``platform/metadata/store/`` other
        than ``read`` on the two entries the deploy seed checks, and every probe
        path, a token value or a neighbour's metadata, the policy reaches.
    """
    store_metadata = {
        pattern: caps
        for pattern, caps in grants.items()
        if pattern.startswith("platform/metadata/store")
    }
    findings = [] if store_metadata == SEED_METADATA else [f"grants {store_metadata}"]
    findings.extend(
        f"{path}: {sorted(effective(grants, path))}"
        for path, expected in {**SEED_METADATA, **SEED_PROBES}.items()
        if effective(grants, path) != expected
    )
    return findings


class TestTheStoreCredentialsSeedPolicy(unittest.TestCase):
    def test_the_deploy_reads_the_metadata_of_both_entries_and_nothing_more(
        self,
    ) -> None:
        self.assertEqual(seed_findings(parse(render("ansible-admin"))), [])

    def test_control_a_wildcard_over_the_store_metadata_fails(self) -> None:
        grants = planted(
            "ansible-admin",
            'path "platform/metadata/store/*" {\n  capabilities = ["read", "list"]\n}',
        )
        self.assertNotEqual(seed_findings(grants), [])

    def test_control_a_deploy_that_reads_the_token_value_fails(self) -> None:
        grants = planted(
            "ansible-admin",
            'path "platform/data/store/semaphore" {\n  capabilities = ["read"]\n}',
        )
        self.assertEqual(
            seed_findings(grants), ["platform/data/store/semaphore: ['read']"]
        )

    def test_control_a_deploy_without_the_grant_fails(self) -> None:
        stanza = (
            'path "{{ OPENBAO_PLATFORM_MOUNT }}/metadata/{{ OPENBAO_STORE_GITEA_PATH }}" {\n'
            '  capabilities = ["read"]\n}\n'
        )
        source = template_source("ansible-admin").replace(stanza, "")
        self.assertNotEqual(source, template_source("ansible-admin"))
        self.assertNotEqual(seed_findings(parse(render("ansible-admin", source))), [])


if __name__ == "__main__":
    unittest.main()
