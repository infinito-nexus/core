from __future__ import annotations

import importlib
import unittest

from utils.cache.files import read_text

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-openbao.test_zone_token_readers"
)
_policies = importlib.import_module(
    "tests.unit.python.roles.web-app-openbao._policy_support"
)
FORMER_GRANT = _unit.FORMER_GRANT
SHARED_ZONE = _unit.SHARED_ZONE
WORKSPACES = _unit.WORKSPACES
ZONE_TOKEN = _unit.ZONE_TOKEN
dns_policy = _unit.dns_policy
PROVISION_POLICY = _policies.PROVISION_POLICY
ROLE_DIR = _policies.ROLE_DIR
effective = _policies.effective
parse = _policies.parse
planted = _policies.planted
provision_policy = _policies.provision_policy
provision_secrets = _policies.provision_secrets
render = _policies.render
transit_policy = _policies.transit_policy
zone_policy = _policies.zone_policy

POLICY_TEMPLATES = ROLE_DIR / "templates/policies"
PROVISION_TREE = 'path "platform/data/provision/*" {\n  capabilities = ["read"]\n}'
PLATFORM_READERS = {
    "ansible-admin": {"create", "read", "update"},
    "dns-broker": {"read"},
}


def identities() -> dict[str, dict[str, set[str]]]:
    """
    Returns:
        The grants per path pattern of every policy OpenBao holds: each
        template under ``templates/policies``, and each workspace policy of
        two workspaces placed in one shared cloudflare zone.
    """
    grants = {
        path.name.removesuffix(".hcl.j2"): parse(
            render(path.name.removesuffix(".hcl.j2"))
        )
        for path in sorted(POLICY_TEMPLATES.glob("*.hcl.j2"))
    }
    for workspace in WORKSPACES:
        for provider in ("", *provision_secrets()):
            suffix = f"-{provider}" if provider else ""
            grants[f"ws-{workspace}-provision{suffix}"] = parse(
                provision_policy(workspace, provider, True, SHARED_ZONE)
            )
        grants[f"ws-{workspace}-zone"] = parse(zone_policy(workspace))
        grants[f"ws-{workspace}-transit"] = parse(transit_policy(workspace))
        grants[f"ws-{workspace}-dns"] = parse(dns_policy(workspace))
    return grants


def reader_findings(grants: dict[str, dict[str, set[str]]]) -> list[str]:
    """
    Args:
        grants: the grants per path pattern of each policy by its name.

    Returns:
        Every policy whose capabilities on the zone token of the shared zone
        differ from ``PLATFORM_READERS``, none for every other policy, and
        every platform reader that is missing.
    """
    findings = [
        f"{name}: {sorted(effective(policy, ZONE_TOKEN))}"
        for name, policy in grants.items()
        if effective(policy, ZONE_TOKEN) != PLATFORM_READERS.get(name, set())
    ]
    findings.extend(
        f"{name}: missing" for name in PLATFORM_READERS if name not in grants
    )
    return findings


class TestOnlyThePlatformReadsTheZoneToken(unittest.TestCase):
    def test_each_identity_reads_the_zone_token_only_as_the_platform(self) -> None:
        grants = identities()
        self.assertTrue(grants)
        self.assertEqual(reader_findings(grants), [])

    def test_control_a_store_that_reads_the_provision_tree_is_found(self) -> None:
        grants = {**identities(), "store": planted("store", PROVISION_TREE)}
        self.assertEqual(reader_findings(grants), ["store: ['read']"])

    def test_control_a_workspace_policy_with_the_former_grant_is_found(self) -> None:
        source = read_text(str(PROVISION_POLICY)) + "\n" + FORMER_GRANT
        grants = {
            **identities(),
            "ws-0b-provision": parse(
                provision_policy("0b", "", True, SHARED_ZONE, source)
            ),
        }
        self.assertEqual(reader_findings(grants), ["ws-0b-provision: ['read']"])

    def test_control_a_missing_broker_policy_is_found(self) -> None:
        grants = {
            name: policy
            for name, policy in identities().items()
            if name != "dns-broker"
        }
        self.assertEqual(reader_findings(grants), ["dns-broker: missing"])


if __name__ == "__main__":
    unittest.main()
