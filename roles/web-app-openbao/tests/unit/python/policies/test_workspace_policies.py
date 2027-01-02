# covers: roles/web-app-openbao/** roles/web-app-openbao/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-keycloak/vars/main.yml roles/web-app-semaphore/vars/main.yml
from __future__ import annotations

import unittest

from utils.cache.files import read_text

from .._policy_support import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    JWT_ACCESSOR,
    NEW_MOUNTS,
    OWN_ZONE,
    PROVISION_POLICY,
    TRANSIT_POLICY,
    WILDCARD,
    covers,
    effective,
    own_policy,
    parse,
    provision_policy,
    provision_secrets,
    render,
    transit_policy,
    zone_policy,
)

HUMAN_POLICIES = ("administrator", "operator", "reader")
ZONE_TOKEN = "platform/data/provision/cloudflare-zones"
OWN_DNS_TOKEN = f"platform/data/provision/cloudflare/{OWN_ZONE}"
FOREIGN_DNS_TOKEN = "platform/data/provision/cloudflare/example.net"
PROBE_HOST = "echoserver"
PROVISION_BASE = {
    "tenant/data/ws-0a-provision/s3": {"read"},
    "tenant/data/ws-0a-provision/dns": {"read"},
    "auth/token/create/ws-0a-dns-child": {"update"},
    "auth/token/create/ws-0a-transit-child": {"update"},
    "platform/data/provision/transit/ws-0a": {"read"},
}
TRANSIT_GRANTS = {
    "transit/datakey/plaintext/ws-0a-provision": {"update"},
    "transit/decrypt/ws-0a-provision": {"update"},
}
FOREIGN_WORKSPACE_PATHS = (
    "tenant/data/ws-0b-provision/s3",
    "tenant/data/ws-0b-provision/providers/hetzner",
    "transit/decrypt/ws-0b-provision",
    "platform/data/provision/transit/ws-0b",
    "auth/token/create",
    "auth/token/create/ws-0b-transit-child",
    "auth/token/create/ws-0b-dns-child",
    FOREIGN_DNS_TOKEN,
    ZONE_TOKEN,
)
BARE_TOKEN_CREATE = 'path "auth/token/create" {\n  capabilities = ["update"]\n}'


def transit_findings(grants: dict[str, set[str]]) -> list[str]:
    """
    Args:
        grants: the capabilities of the transit policy per path pattern.

    Returns:
        Every grant beyond the workspace's own transit datakey and decrypt,
        and every request path of another kind the policy reaches.
    """
    findings = [
        f"{pattern}: {sorted(caps)}"
        for pattern, caps in grants.items()
        if TRANSIT_GRANTS.get(pattern) != caps
    ]
    findings.extend(
        f"{path}: {sorted(effective(grants, path))}"
        for path in (*PROVISION_BASE, *FOREIGN_WORKSPACE_PATHS, ZONE_TOKEN)
        if effective(grants, path)
    )
    return findings


def provider_paths(provider: str, kind: str) -> list[str]:
    """
    Args:
        provider: a provider of ``OPENBAO_PROVISION_SECRETS``.
        kind: ``platform`` or ``workspace``.

    Returns:
        A concrete request path of ``ws-0a`` for each of the provider's path
        templates.
    """
    return [
        path.replace("{workspace}", "ws-0a").replace("*", PROBE_HOST)
        for path in provision_secrets()[provider][kind]
    ]


class TestTheTenantPolicy(unittest.TestCase):
    def test_the_tenant_policy_is_templated_on_the_role(self) -> None:
        role = f"{{{{identity.entity.aliases.{JWT_ACCESSOR}.metadata.role}}}}"
        self.assertEqual(
            parse(render("tenant")),
            {
                f"tenant/data/{role}/*": {"read"},
                f"monitoring/data/{role}/*": {"read"},
                f"monitoring/metadata/{role}/federation/+": {"read", "delete"},
                f"monitoring/data/{role}/released/+": {"create", "read"},
                f"monitoring/metadata/{role}/released/+": {"read"},
                f"monitoring/data/{role}/releasing/+": {"create", "read"},
                f"monitoring/metadata/{role}/releasing/+": {"read"},
                f"monitoring/metadata/{role}/agent/+": {"read", "delete"},
                f"platform/data/monitoring/inventory/{role}/hosts/+": {"read"},
                f"platform/metadata/monitoring/federation/{role}/+": {
                    "read",
                    "delete",
                },
                f"transit/datakey/plaintext/{role}": {"update"},
                f"transit/decrypt/{role}": {"update"},
            },
        )

    def test_no_tenant_path_names_a_workspace_literally(self) -> None:
        for pattern in parse(render("tenant")):
            with self.subTest(pattern=pattern):
                self.assertIn(f"aliases.{JWT_ACCESSOR}.metadata.role", pattern)
                self.assertNotIn("ws-", pattern)

    def test_the_provider_free_provision_role_reads_no_provider_secret(self) -> None:
        for granted in (False, True):
            with self.subTest(granted=granted):
                self.assertEqual(parse(own_policy("", granted)), PROVISION_BASE)

    def test_only_the_zone_role_reads_the_zone_token(self) -> None:
        readers = {
            policy: effective(parse(render(policy)), ZONE_TOKEN)
            for policy in ("tenant", "tenant-export", "export-shared", "store")
        }
        for provider in ("", *provision_secrets()):
            readers[f"ws-0a-provision-{provider}"] = effective(
                parse(own_policy(provider, True)), ZONE_TOKEN
            )
        readers["ws-0a-zone"] = effective(parse(zone_policy("0a")), ZONE_TOKEN)
        self.assertEqual(
            {policy: caps for policy, caps in readers.items() if caps},
            {"ws-0a-zone": {"read"}},
        )

    def test_the_zone_policy_reaches_its_own_workspace_and_the_zone_token_only(
        self,
    ) -> None:
        self.assertEqual(
            parse(zone_policy("0a")),
            {
                "tenant/data/ws-0a-provision/s3": {"read"},
                "auth/token/create/ws-0a-transit-child": {"update"},
                "platform/data/provision/transit/ws-0a": {"read"},
                ZONE_TOKEN: {"read"},
            },
        )

    def test_the_zone_policy_reads_no_other_workspace_or_provider(self) -> None:
        grants = parse(zone_policy("0a"))
        for path in (
            "auth/token/create",
            "auth/token/create/ws-0b-transit-child",
            "tenant/data/ws-0b-provision/s3",
            "tenant/data/ws-0a-provision/proxmox",
            "tenant/data/ws-0a/x",
            "transit/decrypt/ws-0b-provision",
            "platform/data/provision/transit/ws-0b",
            "platform/data/provision/hetzner",
            "platform/data/provision/cloudflare/example.org",
        ):
            with self.subTest(path=path):
                self.assertEqual(effective(grants, path), set())


def foreign_findings(grants: dict[str, set[str]], provider: str) -> list[str]:
    """
    Args:
        grants: the capabilities of a provider role's policy per path pattern.
        provider: the provider of that role.

    Returns:
        Every secret of another provider and of another workspace the policy
        reaches, and the zone token of any zone, its own included, which only
        the DNS broker reads.
    """
    foreign = [
        path
        for other in provision_secrets()
        if other != provider
        for kind in ("platform", "workspace")
        for path in provider_paths(other, kind)
    ]
    return [
        f"{path}: {sorted(effective(grants, path))}"
        for path in (*foreign, *FOREIGN_WORKSPACE_PATHS, OWN_DNS_TOKEN)
        if effective(grants, path)
    ]


class TestTheProvisionPolicies(unittest.TestCase):
    def test_a_provision_run_reads_its_own_provider_only(self) -> None:
        for provider in provision_secrets():
            for granted in (False, True):
                with self.subTest(provider=provider, granted=granted):
                    grants = parse(own_policy(provider, granted))
                    self.assertEqual(foreign_findings(grants, provider), [])

    def test_control_a_planted_wildcard_reaches_every_provider(self) -> None:
        source = read_text(str(PROVISION_POLICY)) + "\n" + WILDCARD + "\n"
        findings = foreign_findings(parse(own_policy("incus", True, source)), "incus")
        self.assertIn("platform/data/provision/hetzner: ['read']", findings)

    def test_control_a_bare_token_create_mints_any_child(self) -> None:
        source = read_text(str(PROVISION_POLICY)) + "\n" + BARE_TOKEN_CREATE + "\n"
        for provider in ("", *provision_secrets()):
            with self.subTest(provider=provider):
                findings = foreign_findings(
                    parse(own_policy(provider, True, source)), provider
                )
                self.assertIn("auth/token/create: ['update']", findings)

    def test_the_policy_reads_the_token_of_no_zone(self) -> None:
        for zone in (OWN_ZONE, "example.net"):
            grants = parse(provision_policy("0a", "hetzner", True, zone))
            for path in (OWN_DNS_TOKEN, FOREIGN_DNS_TOKEN):
                with self.subTest(zone=zone, path=path):
                    self.assertEqual(effective(grants, path), set())

    def test_the_platform_secrets_need_the_store_switch(self) -> None:
        for provider in provision_secrets():
            denied = parse(own_policy(provider, False))
            granted = parse(own_policy(provider, True))
            for path in provider_paths(provider, "platform"):
                with self.subTest(provider=provider, path=path):
                    self.assertEqual(effective(denied, path), set())
                    self.assertEqual(effective(granted, path), {"read"})
            for path in provider_paths(provider, "workspace"):
                with self.subTest(provider=provider, path=path):
                    self.assertEqual(effective(denied, path), {"read"})
                    self.assertEqual(effective(granted, path), {"read"})

    def test_control_a_policy_that_ignores_the_switch_fails(self) -> None:
        original = read_text(str(PROVISION_POLICY))
        source = original.replace(" if WORKSPACE_PLATFORM_TOKENS else []", "")
        self.assertNotEqual(source, original)
        denied = parse(own_policy("hetzner", False, source))
        self.assertEqual(effective(denied, "platform/data/provision/hetzner"), {"read"})

    def test_a_provider_policy_adds_only_its_provider_to_the_run(self) -> None:
        for provider in provision_secrets():
            with self.subTest(provider=provider):
                grants = parse(own_policy(provider, True))
                extra = {
                    path: caps
                    for path, caps in grants.items()
                    if path not in PROVISION_BASE
                }
                expected = {
                    path.replace("{workspace}", "ws-0a"): {"read"}
                    for kind in ("platform", "workspace")
                    for path in provision_secrets()[provider][kind]
                }
                self.assertEqual(extra, expected)


class TestTheTransitPolicy(unittest.TestCase):
    def test_the_child_token_reaches_its_own_transit_key_only(self) -> None:
        self.assertEqual(transit_findings(parse(transit_policy("0a"))), [])

    def test_control_a_planted_wildcard_reaches_a_secret(self) -> None:
        source = read_text(str(TRANSIT_POLICY)) + "\n" + WILDCARD + "\n"
        findings = transit_findings(parse(transit_policy("0a", source)))
        self.assertIn("platform/data/provision/*: ['read']", findings)

    def test_no_role_policy_reaches_the_transit_key_itself(self) -> None:
        policies = [
            own_policy(provider, True) for provider in ("", *provision_secrets())
        ]
        policies.append(zone_policy("0a"))
        for policy in policies:
            for path in TRANSIT_GRANTS:
                with self.subTest(path=path):
                    self.assertEqual(effective(parse(policy), path), set())


class TestThePlatformReaders(unittest.TestCase):
    def test_no_platform_reader_reaches_the_new_mounts(self) -> None:
        probes = [
            f"{mount}/{kind}/ws-0a/x"
            for mount in NEW_MOUNTS
            for kind in ("data", "metadata")
        ] + [f"{mount}/data/store/semaphore" for mount in NEW_MOUNTS]
        for policy in HUMAN_POLICIES:
            grants = parse(render(policy))
            for path in probes:
                with self.subTest(policy=policy, path=path):
                    self.assertEqual(
                        [pattern for pattern in grants if covers(pattern, path)], []
                    )


if __name__ == "__main__":
    unittest.main()
