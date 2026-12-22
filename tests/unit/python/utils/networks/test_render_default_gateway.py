from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_str
from utils.networks.render import (
    BRIDGE_NAME_OPTION,
    render_compose_networks,
    render_container_networks,
)

from ._render_helpers import (
    _const_lookup_config,
    _const_lookup_database,
    _database,
    _entity_name,
)

POSTGRES = {
    "role": "svc-db-postgres",
    "entity_name": "postgres",
    "provides": "postgres",
    "overlay": {"modes": ["compose"], "topology": "shared_net"},
}
CLOUD = {
    "role": "web-app-nextcloud",
    "entity_name": "nextcloud",
    "provides": "nextcloud",
    "overlay": {"modes": ["compose"], "topology": "shared_net"},
}
REGISTRY = {"postgres": POSTGRES, "nextcloud": CLOUD}
CONSUMER = {
    "services.postgres.enabled": True,
    "services.postgres.shared": True,
}


def _networks(application_id: str, default_gateway: bool, **kwargs) -> dict:
    lookup_database = kwargs.pop("lookup_database", _const_lookup_database())
    rendered = render_container_networks(
        application_id=application_id,
        deployment_mode="compose",
        registry=REGISTRY,
        entity_name=_entity_name,
        lookup_config=_const_lookup_config(**CONSUMER),
        lookup_database=lookup_database,
        default_gateway=default_gateway,
        **kwargs,
    )
    return load_yaml_str(rendered)["networks"] if rendered else {}


def _compose(application_id: str, bridge_name: str) -> str:
    return render_compose_networks(
        application_id=application_id,
        deployment_mode="compose",
        registry=REGISTRY,
        entity_name=_entity_name,
        lookup_config=_const_lookup_config(
            **CONSUMER, **{"networks.local.subnet": "192.168.101.0/24"}
        ),
        lookup_database=_const_lookup_database(),
        bridge_name=bridge_name,
    )


def routes_out_through(networks: dict) -> list[str]:
    priorities = {
        name: (settings or {}).get("gw_priority", 0)
        for name, settings in networks.items()
    }
    if not priorities:
        return []
    top = max(priorities.values())
    return sorted(name for name, priority in priorities.items() if priority == top)


class TestDefaultGateway(unittest.TestCase):
    def test_a_dual_homed_scoped_service_routes_out_only_through_its_own_network(
        self,
    ):
        networks = _networks("web-app-agent", True)
        self.assertEqual({"postgres", "default"}, set(networks))
        self.assertEqual(["default"], routes_out_through(networks))

    def test_without_the_pin_the_shared_network_competes_for_the_gateway(self):
        networks = _networks("web-app-agent", False)
        self.assertEqual({"postgres", "default"}, set(networks))
        self.assertEqual(["default", "postgres"], routes_out_through(networks))

    def test_the_pin_keeps_the_default_aliases(self):
        networks = _networks("web-app-agent", True, aliases=["agent.example"])
        self.assertEqual(["agent.example"], networks["default"]["aliases"])
        self.assertEqual(["default"], routes_out_through(networks))

    def test_an_internal_service_with_egress_routes_out_through_default(self):
        networks = _networks("web-app-agent", True, internal="backend", egress=True)
        self.assertEqual(["default"], routes_out_through(networks))

    def test_a_scoped_service_without_its_own_network_is_refused(self):
        with self.assertRaises(ValueError):
            _networks("svc-ai-agent", True, lookup_database=_database(False))
        with self.assertRaises(ValueError):
            _networks("svc-db-postgres", True, own_network_only=True)

    def test_a_shared_net_provider_is_refused_the_pin_and_the_bridge_name(self):
        with self.assertRaisesRegex(ValueError, "shared_net provider"):
            _networks("web-app-nextcloud", True)
        with self.assertRaisesRegex(ValueError, "shared_net provider"):
            _compose("web-app-nextcloud", "br-nextcloud")

    def test_unpinned_the_shared_net_provider_stays_dual_homed(self):
        networks = _networks("web-app-nextcloud", False)
        self.assertIn("nextcloud", networks)
        self.assertIn("default", networks)
        self.assertIn(
            "default", load_yaml_str(_compose("web-app-nextcloud", ""))["networks"]
        )
        self.assertIn(BRIDGE_NAME_OPTION, _compose("web-app-agent", "br-agent"))

    def test_the_refusals_only_apply_to_a_pinned_service(self):
        self.assertEqual(
            {"postgres"},
            set(_networks("svc-ai-agent", False, lookup_database=_database(False))),
        )
        self.assertEqual(
            {"postgres"},
            set(_networks("svc-db-postgres", False, own_network_only=True)),
        )


if __name__ == "__main__":
    unittest.main()
