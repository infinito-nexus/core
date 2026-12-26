# covers: tests/unit/python/utils/networks/_render_helpers.py utils/networks/dual_stack.py utils/networks/plan.py
from __future__ import annotations

import unittest

from utils.networks.dual_stack import (
    FORCE_BRIDGE_PATH,
    INDEX_PATH,
    STATE_PATH,
    ipv6_off,
    role_subnet6,
)
from utils.networks.plan import role_ipv6_network

from ._render_helpers import _role_lookup_config

ULA = "fd3c:9a51:7e02::/48"
PROVIDER = "svc-db-postgres"
CONSUMER = "web-app-matomo"
VERIFIED = {STATE_PATH: "verified"}


def _subnet6(per_role, *, ipv6_active=True, ula=ULA, mode="compose"):
    return role_subnet6(
        PROVIDER,
        ipv6_active=ipv6_active,
        ula_prefix=ula,
        deployment_mode=mode,
        lookup_config=_role_lookup_config(per_role),
    )


def _provider(**extra):
    return {INDEX_PATH: 5, **VERIFIED, **extra}


class TestRoleSubnet6(unittest.TestCase):
    def test_a_verified_role_gets_its_64(self):
        self.assertEqual(_subnet6({PROVIDER: _provider()}), role_ipv6_network(ULA, 5))

    def test_the_ipv4_only_flavor_renders_no_64(self):
        self.assertEqual(_subnet6({PROVIDER: _provider()}, ipv6_active=False), "")

    def test_an_empty_ula_prefix_renders_no_64(self):
        self.assertEqual(_subnet6({PROVIDER: _provider()}, ula=""), "")

    def test_a_pending_unsupported_or_undeclared_role_stays_ipv4(self):
        for state in ({STATE_PATH: "pending"}, {STATE_PATH: "unsupported"}, {}):
            with self.subTest(state=state):
                self.assertEqual(_subnet6({PROVIDER: {INDEX_PATH: 5, **state}}), "")

    def test_a_network_without_index_stays_ipv4(self):
        self.assertEqual(_subnet6({PROVIDER: VERIFIED}), "")

    def test_unverified_consumers_do_not_hold_the_network_back(self):
        self.assertEqual(
            _subnet6(
                {
                    PROVIDER: _provider(),
                    CONSUMER: {
                        "services.postgres.enabled": True,
                        "services.postgres.shared": True,
                    },
                }
            ),
            role_ipv6_network(ULA, 5),
        )

    def test_a_swarm_overlay_stays_ipv4(self):
        self.assertEqual(_subnet6({PROVIDER: _provider()}, mode="swarm"), "")

    def test_a_force_bridge_network_in_swarm_follows_the_role(self):
        self.assertEqual(
            _subnet6({PROVIDER: _provider(**{FORCE_BRIDGE_PATH: True})}, mode="swarm"),
            role_ipv6_network(ULA, 5),
        )


class TestIpv6Off(unittest.TestCase):
    def _off(self, state, dual):
        return ipv6_off(
            CONSUMER,
            [PROVIDER, CONSUMER],
            subnet6_of=lambda role: "fd3c:9a51:7e02:5::/64" if role in dual else "",
            lookup_config=_role_lookup_config({CONSUMER: state}),
        )

    def test_an_unverified_role_joining_a_dual_stack_network_keeps_ipv6_off(self):
        for state in ({STATE_PATH: "pending"}, {STATE_PATH: "unsupported"}, {}):
            with self.subTest(state=state):
                self.assertTrue(self._off(state, {PROVIDER}))

    def test_an_unverified_role_on_ipv4_networks_only_keeps_ipv6_on(self):
        self.assertFalse(self._off({STATE_PATH: "pending"}, set()))

    def test_a_verified_role_keeps_ipv6_on(self):
        self.assertFalse(self._off(VERIFIED, {PROVIDER}))


if __name__ == "__main__":
    unittest.main()
