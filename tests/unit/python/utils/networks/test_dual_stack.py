from __future__ import annotations

import unittest

from utils.networks.dual_stack import (
    INDEX_PATH,
    STATE_PATH,
    role_subnet6,
    unverified_consumers,
)
from utils.networks.plan import role_ipv6_network

from ._render_helpers import _const_lookup_database, _role_lookup_config

ULA = "fd3c:9a51:7e02::/48"
PROVIDER = "svc-db-postgres"
REGISTRY = {
    "postgres": {
        "role": PROVIDER,
        "entity_name": "postgres",
        "overlay": {"modes": ["compose"], "topology": "shared_net"},
    },
}
CONSUMING = {"services.postgres.enabled": True, "services.postgres.shared": True}
VERIFIED = {STATE_PATH: "verified"}


def _subnet6(per_role, *, ipv6_active=True, ula=ULA, mode="compose"):
    return role_subnet6(
        PROVIDER,
        ipv6_active=ipv6_active,
        ula_prefix=ula,
        deployment_mode=mode,
        registry=REGISTRY,
        application_ids=sorted(per_role),
        lookup_config=_role_lookup_config(per_role),
        lookup_database=_const_lookup_database(),
    )


def _provider(**extra):
    return {INDEX_PATH: 5, **VERIFIED, **extra}


class TestRoleSubnet6(unittest.TestCase):
    def test_a_verified_provider_without_consumers_gets_its_64(self):
        self.assertEqual(_subnet6({PROVIDER: _provider()}), role_ipv6_network(ULA, 5))

    def test_the_ipv4_only_flavor_renders_no_64(self):
        self.assertEqual(_subnet6({PROVIDER: _provider()}, ipv6_active=False), "")

    def test_an_empty_ula_prefix_renders_no_64(self):
        self.assertEqual(_subnet6({PROVIDER: _provider()}, ula=""), "")

    def test_a_pending_or_undeclared_role_stays_ipv4(self):
        for state in ({STATE_PATH: "pending"}, {}):
            with self.subTest(state=state):
                self.assertEqual(_subnet6({PROVIDER: {INDEX_PATH: 5, **state}}), "")

    def test_a_network_without_index_stays_ipv4(self):
        self.assertEqual(_subnet6({PROVIDER: VERIFIED}), "")

    def test_one_unverified_consumer_keeps_the_shared_network_ipv4(self):
        self.assertEqual(
            _subnet6(
                {
                    PROVIDER: _provider(),
                    "web-app-gitea": {**CONSUMING, **VERIFIED},
                    "web-app-matomo": CONSUMING,
                }
            ),
            "",
        )

    def test_verified_consumers_let_the_shared_network_go_dual_stack(self):
        self.assertEqual(
            _subnet6(
                {
                    PROVIDER: _provider(),
                    "web-app-gitea": {**CONSUMING, **VERIFIED},
                    "web-app-matomo": {**CONSUMING, **VERIFIED},
                }
            ),
            role_ipv6_network(ULA, 5),
        )

    def test_an_unverified_role_that_does_not_consume_is_ignored(self):
        self.assertEqual(
            _subnet6({PROVIDER: _provider(), "web-app-matomo": {}}),
            role_ipv6_network(ULA, 5),
        )

    def test_a_consumer_counts_only_in_the_overlay_modes(self):
        self.assertEqual(
            _subnet6(
                {PROVIDER: _provider(), "web-app-matomo": CONSUMING}, mode="swarm"
            ),
            role_ipv6_network(ULA, 5),
        )


class TestUnverifiedConsumers(unittest.TestCase):
    def test_lists_the_unverified_consumers_in_order(self):
        per_role = {
            PROVIDER: _provider(),
            "web-app-gitea": CONSUMING,
            "web-app-listmonk": {**CONSUMING, **VERIFIED},
            "web-app-matomo": CONSUMING,
            "web-app-mobilizon": {},
        }
        self.assertEqual(
            unverified_consumers(
                PROVIDER,
                deployment_mode="compose",
                registry=REGISTRY,
                application_ids=sorted(per_role),
                lookup_config=_role_lookup_config(per_role),
                lookup_database=_const_lookup_database(),
            ),
            ["web-app-gitea", "web-app-matomo"],
        )

    def test_a_role_that_provides_nothing_has_no_consumers(self):
        self.assertEqual(
            unverified_consumers(
                "web-app-gitea",
                deployment_mode="compose",
                registry=REGISTRY,
                application_ids=["web-app-gitea", "web-app-matomo"],
                lookup_config=_role_lookup_config({"web-app-matomo": CONSUMING}),
                lookup_database=_const_lookup_database(),
            ),
            [],
        )


if __name__ == "__main__":
    unittest.main()
