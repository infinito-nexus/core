from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_str
from utils.networks.render import (
    BRIDGE_MTU_OPTION,
    BRIDGE_NAME_OPTION,
    render_compose_networks,
)

from ._render_helpers import _const_lookup_config, _const_lookup_database, _entity_name

SUBNET = {"networks.local.subnet": "192.168.101.0/24"}


def _render(deployment_mode: str, bridge_name: str, bridge_mtu=None, **kwargs) -> str:
    return render_compose_networks(
        application_id="web-app-agent",
        deployment_mode=deployment_mode,
        registry={},
        entity_name=_entity_name,
        lookup_config=_const_lookup_config(**SUBNET),
        lookup_database=_const_lookup_database(),
        bridge_mtu=bridge_mtu,
        bridge_name=bridge_name,
        **kwargs,
    )


class TestRenderBridgeName(unittest.TestCase):
    def test_a_bridge_name_is_rendered_only_when_set(self):
        named = load_yaml_str(_render("compose", "wgs0123456789ab", 1400))
        self.assertEqual(
            {BRIDGE_MTU_OPTION: "1400", BRIDGE_NAME_OPTION: "wgs0123456789ab"},
            named["networks"]["default"]["driver_opts"],
        )
        unnamed = {
            None: None,
            1400: {BRIDGE_MTU_OPTION: "1400"},
        }
        for bridge_mtu, driver_opts in unnamed.items():
            with self.subTest(bridge_mtu=bridge_mtu):
                network = load_yaml_str(_render("compose", "", bridge_mtu))["networks"][
                    "default"
                ]
                self.assertEqual(driver_opts, network.get("driver_opts"))

    def test_a_swarm_overlay_never_carries_a_bridge_name(self):
        network = load_yaml_str(_render("swarm", "wgs0123456789ab"))["networks"][
            "default"
        ]
        self.assertNotIn(BRIDGE_NAME_OPTION, network["driver_opts"])

    def test_internal_networks_never_carry_the_bridge_name(self):
        rendered = load_yaml_str(
            _render("compose", "wgs0123456789ab", 1400, internal=("backend",))
        )
        internal = rendered["networks"]["backend"]
        self.assertNotIn(BRIDGE_NAME_OPTION, internal.get("driver_opts") or {})


if __name__ == "__main__":
    unittest.main()
