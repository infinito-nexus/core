from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from .test_policies import (
    PROVISION_POLICY,
    ROLE_DIR,
    covers,
    effective,
    literal_vars,
    parse,
    provision_policy,
    provision_secrets,
    render,
)
from .test_workspace_roles import DNS, IDS, apply_accepts

SHARED_ZONE = "ws.example.org"
ZONE_TOKEN = f"platform/data/provision/cloudflare/{SHARED_ZONE}"
WORKSPACES = ("0a", "0b")
FORMER_GRANT = (
    'path "{{ OPENBAO_PLATFORM_MOUNT }}/data/provision/cloudflare/'
    '{{ workspace_dns.zone }}" {\n  capabilities = ["read"]\n}\n'
)
BROKER_GRANTS = {
    "platform/data/provision/cloudflare/*": {"read"},
    "platform/data/provision/dns-scope/*": {"read"},
}
BROKER_DENIED = (
    "platform/data/provision/cloudflare-zones",
    "platform/data/provision/hetzner",
    "platform/data/provision/transit/ws-0a",
    "tenant/data/ws-0a-provision/dns",
    "transit/decrypt/ws-0a-provision",
    "auth/token/create",
    "auth/token/create/ws-0a-dns-child",
)
DNS_POLICY = ROLE_DIR / "templates/workspace/dns_policy.hcl.j2"


def dns_policy(workspace: str) -> str:
    """
    Args:
        workspace: the workspace id without its ``ws-`` prefix.

    Returns:
        The policy ``ws-<id>-dns`` of the token a run hands the DNS broker.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    return env.from_string(read_text(str(DNS_POLICY))).render(
        **literal_vars(), WORKSPACE=workspace
    )


class TestNoWorkspacePolicyReadsTheZoneToken(unittest.TestCase):
    def test_no_provision_policy_of_a_cloudflare_workspace_names_the_zone_token(
        self,
    ) -> None:
        for workspace in WORKSPACES:
            for provider in ("", *provision_secrets()):
                for granted in (False, True):
                    with self.subTest(
                        workspace=workspace, provider=provider, granted=granted
                    ):
                        grants = parse(
                            provision_policy(workspace, provider, granted, SHARED_ZONE)
                        )
                        self.assertEqual(
                            [
                                pattern
                                for pattern in grants
                                if covers(pattern, ZONE_TOKEN)
                            ],
                            [],
                        )

    def test_control_the_former_grant_hands_every_workspace_of_the_zone_its_token(
        self,
    ) -> None:
        source = read_text(str(PROVISION_POLICY)) + "\n" + FORMER_GRANT
        for workspace in WORKSPACES:
            with self.subTest(workspace=workspace):
                grants = parse(
                    provision_policy(workspace, "", True, SHARED_ZONE, source)
                )
                self.assertEqual(effective(grants, ZONE_TOKEN), {"read"})


class TestOnlyThePlatformReadsTheZoneToken(unittest.TestCase):
    def test_the_deploy_writes_the_broker_policy(self) -> None:
        self.assertIn(
            "dns-broker",
            load_yaml_any(str(ROLE_DIR / ROLE_FILE_VARS_MAIN))[
                "OPENBAO_TENANCY_POLICIES"
            ],
        )

    def test_the_broker_reads_the_zone_tokens_and_the_dns_scopes_alone(self) -> None:
        grants = parse(render("dns-broker"))
        self.assertEqual(grants, BROKER_GRANTS)
        for path in BROKER_DENIED:
            with self.subTest(path=path):
                self.assertEqual(effective(grants, path), set())

    def test_the_broker_caller_of_a_workspace_only_looks_itself_up(self) -> None:
        for workspace in WORKSPACES:
            with self.subTest(workspace=workspace):
                self.assertEqual(
                    parse(dns_policy(workspace)),
                    {"auth/token/lookup-self": {"read"}},
                )

    def test_a_provision_role_mints_the_broker_caller_of_its_own_workspace_only(
        self,
    ) -> None:
        for provider in ("", *provision_secrets()):
            with self.subTest(provider=provider):
                grants = parse(provision_policy("0a", provider, True, SHARED_ZONE))
                self.assertEqual(
                    effective(grants, "auth/token/create/ws-0a-dns-child"), {"update"}
                )
                for path in ("auth/token/create/ws-0b-dns-child", "auth/token/create"):
                    self.assertEqual(effective(grants, path), set())


class TestTheDnsScopeTheBrokerTrusts(unittest.TestCase):
    def test_apply_pins_a_zone_id_of_letters_and_digits_or_none(self) -> None:
        for zone_id in (
            "",
            "0123456789abcdef0123456789abcdef",
            "Z0123456789ABCDEFGHIJ",
        ):
            with self.subTest(zone_id=zone_id):
                self.assertTrue(
                    apply_accepts(IDS, workspace_dns={**DNS, "zone_id": zone_id})
                )

    def test_apply_refuses_a_zone_id_that_leaves_the_scope_command(self) -> None:
        for zone_id in ('x" ; true', "a'b", "a b", "a/b", "x" * 65, None):
            with self.subTest(zone_id=zone_id):
                self.assertFalse(
                    apply_accepts(IDS, workspace_dns={**DNS, "zone_id": zone_id})
                )


if __name__ == "__main__":
    unittest.main()
