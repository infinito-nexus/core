# covers: ansible.cfg
from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_str
from utils.networks.render import render_compose_networks, render_container_networks

from ._render_helpers import _const_lookup_config, _const_lookup_database, _entity_name

APP = "web-app-semaphore"
SUBNET = "192.168.216.0/24"
ISOLATED_BRIDGE = {
    "driver": "bridge",
    "driver_opts": {"com.docker.network.bridge.gateway_mode_ipv4": "isolated"},
    "internal": True,
}


def compose(mode, **kwargs):
    """Args:
    mode: compose or swarm.
    kwargs: the internal network arguments of ``compose_networks``.

    Returns:
        The rendered top-level block.
    """
    return render_compose_networks(
        application_id=APP,
        deployment_mode=mode,
        registry={},
        entity_name=_entity_name,
        lookup_config=_const_lookup_config(**{"networks.local.subnet": SUBNET}),
        lookup_database=_const_lookup_database(),
        **kwargs,
    )


MAIL_REGISTRY = {
    "email": {
        "role": "web-app-stalwart",
        "entity_name": "stalwart",
        "overlay": {
            "modes": ["compose", "swarm"],
            "topology": "shared_net",
            "consumer": {"key": "email"},
        },
    },
}
MAIL_CONSUMER = {"services.email.enabled": True, "services.email.shared": True}


def attachment(registry=None, consumer=None, **kwargs):
    """Args:
    registry: the service registry; empty when None.
    consumer: config paths the role answers besides its subnet.
    kwargs: the internal network arguments of ``container_networks``.

    Returns:
        The networks a service joins.
    """
    rendered = render_container_networks(
        application_id=APP,
        deployment_mode="compose",
        registry=registry or {},
        entity_name=_entity_name,
        lookup_config=_const_lookup_config(
            **{"networks.local.subnet": SUBNET, **(consumer or {})}
        ),
        lookup_database=_const_lookup_database(),
        **kwargs,
    )
    return load_yaml_str(rendered)["networks"]


class TestInternalNetworks(unittest.TestCase):
    def test_compose_defines_the_internal_network_after_the_role_networks(self):
        plain = compose("compose")
        extended = compose("compose", internal=("export",))
        self.assertTrue(extended.startswith(plain))
        networks = load_yaml_str(extended)["networks"]
        self.assertEqual(networks["export"], ISOLATED_BRIDGE)
        self.assertEqual(networks["default"]["name"], "semaphore")

    def test_an_internal_bridge_keeps_its_mtu_next_to_the_isolated_gateway(self):
        networks = load_yaml_str(
            compose("compose", internal=("export",), bridge_mtu=1400)
        )["networks"]
        self.assertEqual(
            networks["export"]["driver_opts"],
            {
                "com.docker.network.driver.mtu": "1400",
                "com.docker.network.bridge.gateway_mode_ipv4": "isolated",
            },
        )

    def test_negative_control_the_role_bridge_keeps_its_gateway(self):
        networks = load_yaml_str(
            compose("compose", internal=("export",), bridge_mtu=1400)
        )["networks"]
        self.assertNotIn(
            "com.docker.network.bridge.gateway_mode_ipv4",
            networks["default"].get("driver_opts", {}),
        )

    def test_swarm_defines_an_encrypted_internal_overlay(self):
        networks = load_yaml_str(compose("swarm", internal=("export",)))["networks"]
        self.assertEqual(
            networks["export"],
            {
                "driver": "overlay",
                "driver_opts": {"encrypted": "true"},
                "internal": True,
            },
        )
        unencrypted = load_yaml_str(
            compose("swarm", internal=("export",), swarm_encrypted=False)
        )["networks"]
        self.assertEqual(unencrypted["export"]["driver_opts"], {"encrypted": "false"})

    def test_a_project_of_its_own_defines_only_its_internal_network(self):
        networks = load_yaml_str(
            compose(
                "swarm", internal=("workspace",), internal_only=True, node_local=True
            )
        )["networks"]
        self.assertEqual(networks, {"workspace": ISOLATED_BRIDGE})
        self.assertEqual(compose("compose", internal_only=True), "")

    def test_a_member_joins_only_the_internal_network(self):
        self.assertEqual(attachment(internal="export"), {"export": {}})

    def test_the_egress_member_also_joins_default_without_an_alias(self):
        self.assertEqual(
            attachment(internal="export", egress=True), {"export": {}, "default": {}}
        )

    def test_the_egress_joins_the_role_network_a_reached_host_names(self):
        self.assertEqual(
            attachment(
                MAIL_REGISTRY,
                MAIL_CONSUMER,
                internal="export",
                egress=True,
                reach=("auth.example.onion", "stalwart", "stalwart"),
            ),
            {"export": {}, "default": {}, "stalwart": {}},
        )

    def test_negative_control_a_reached_host_outside_the_role_networks_adds_none(self):
        self.assertEqual(
            attachment(
                MAIL_REGISTRY,
                MAIL_CONSUMER,
                internal="export",
                egress=True,
                reach=("mail.example.com",),
            ),
            {"export": {}, "default": {}},
        )
        self.assertEqual(
            attachment(
                MAIL_REGISTRY, internal="export", egress=True, reach=("stalwart",)
            ),
            {"export": {}, "default": {}},
        )

    def test_negative_control_a_member_without_egress_ignores_reach(self):
        self.assertEqual(
            attachment(
                MAIL_REGISTRY, MAIL_CONSUMER, internal="export", reach=("stalwart",)
            ),
            {"export": {}},
        )

    def test_a_served_internal_network_is_joined_next_to_the_role_networks(self):
        networks = attachment(serves=("export",))
        self.assertEqual(networks["export"], {})
        self.assertIn("default", networks)

    def test_negative_control_without_serves_no_internal_network_is_joined(self):
        self.assertNotIn("export", attachment())
        self.assertNotIn("export", attachment(serves=()))

    def test_an_invalid_served_name_is_refused(self):
        for name in ("", "default", "a b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                attachment(serves=(name,))

    def test_a_bare_string_for_serves_is_refused(self):
        with self.assertRaises(TypeError):
            attachment(serves="export")

    def test_negative_control_a_service_without_internal_joins_default(self):
        self.assertIn("default", attachment())
        self.assertNotIn("export", attachment(egress=True))

    def test_an_invalid_internal_name_is_refused(self):
        for name in ("", "default", "a b", "x:y"):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    attachment(internal=name)
                with self.assertRaises(ValueError):
                    compose("compose", internal=(name,))


if __name__ == "__main__":
    unittest.main()
