# covers: ansible.cfg
"""Unit tests for the pure-Python networks renderer that backs the
``compose_networks`` and ``container_networks`` lookup plugins.

The integration test in ``tests/integration/infrastructure/compose/
test_networks_render.py`` pins the full rendered YAML for representative
scenarios; these unit tests cover the helper predicates and edge cases
(empty registries, missing modes, alias defaults, canonical aliases) so
regressions surface with a precise failure rather than a snapshot diff.
"""

from __future__ import annotations

import unittest
from typing import ClassVar

from utils.cache.yaml import load_yaml_str
from utils.networks.dual_stack import (
    ENDPOINT_IPV6_OFF,
    IPV6_OFF_SYSCTL,
    STATE_PATH,
)
from utils.networks.render import render_compose_networks, render_container_networks

from ._render_helpers import (
    _const_lookup_config,
    _const_lookup_database,
    _entity_name,
    _role_lookup_config,
)


class TestRenderComposeNetworks(unittest.TestCase):
    def test_provider_swarm_emits_only_default(self):
        registry = {
            "openresty": {
                "role": "svc-prx-openresty",
                "entity_name": "openresty",
                "overlay": {"modes": ["swarm"], "topology": "default_net"},
            },
        }
        rendered = render_compose_networks(
            application_id="svc-prx-openresty",
            deployment_mode="swarm",
            registry=registry,
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
        )
        networks = load_yaml_str(rendered)["networks"]
        self.assertEqual(networks["default"]["driver"], "overlay")
        self.assertNotIn("external", networks.get("openresty", {}))

    def test_provider_compose_falls_back_to_bridge(self):
        registry = {
            "openresty": {
                "role": "svc-prx-openresty",
                "entity_name": "openresty",
                "overlay": {"modes": ["swarm"], "topology": "default_net"},
            },
        }
        rendered = render_compose_networks(
            application_id="svc-prx-openresty",
            deployment_mode="compose",
            registry=registry,
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(
                **{"networks.local.subnet": "10.0.0.0/24"}
            ),
            lookup_database=_const_lookup_database(),
        )
        default = load_yaml_str(rendered)["networks"]["default"]
        self.assertEqual(default["driver"], "bridge")
        self.assertEqual(default["ipam"]["config"], [{"subnet": "10.0.0.0/24"}])

    def test_svc_db_provider_suppresses_default_block(self):
        registry = {
            "mariadb": {
                "role": "svc-db-mariadb",
                "entity_name": "mariadb",
                "overlay": {"modes": ["swarm"], "topology": "shared_net"},
            },
        }
        rendered = render_compose_networks(
            application_id="svc-db-mariadb",
            deployment_mode="swarm",
            registry=registry,
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
        )
        networks = load_yaml_str(rendered)["networks"]
        self.assertEqual(networks["mariadb"], {"external": True})
        self.assertNotIn("default", networks)

    def test_empty_own_entity_swarm_omits_name(self):
        rendered = render_compose_networks(
            application_id="svc-runner",
            deployment_mode="swarm",
            registry={},
            entity_name=lambda _role: "",
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
        )
        default = load_yaml_str(rendered)["networks"]["default"]
        self.assertEqual(default["driver"], "overlay")
        self.assertNotIn("name", default)

    def test_node_local_swarm_container_networks_compose_shape(self):
        rendered = render_container_networks(
            application_id="svc-runner",
            deployment_mode="swarm",
            registry={},
            entity_name=lambda _role: "",
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
            node_local=True,
        )
        expected = render_container_networks(
            application_id="svc-runner",
            deployment_mode="compose",
            registry={},
            entity_name=lambda _role: "",
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
        )
        self.assertEqual(rendered, expected)

    def test_a_role_with_nothing_to_attach_keeps_its_default(self):
        """Without it compose falls back to `<project>_default`, which the
        `<entity>` bridge labelled as that project's default shadows: the start
        fails with `network <project>_default not found`."""
        for render in (render_container_networks, render_compose_networks):
            for role in ("svc-ai-mcp-adapter", "svc-db-nothing"):
                with self.subTest(render=render.__name__, role=role):
                    rendered = render(
                        application_id=role,
                        deployment_mode="compose",
                        registry={},
                        entity_name=_entity_name,
                        lookup_config=_const_lookup_config(),
                        lookup_database=_const_lookup_database(),
                    )
                    self.assertIn("  default:", rendered)
                    self.assertNotEqual(rendered.strip(), "networks:")

    def test_a_role_that_keeps_the_default_still_renders_it(self):
        """The guard must not swallow the default attachment it sits behind."""
        for render in (render_container_networks, render_compose_networks):
            with self.subTest(render=render.__name__):
                self.assertIn(
                    "default:",
                    render(
                        application_id="web-app-anything",
                        deployment_mode="compose",
                        registry={},
                        entity_name=_entity_name,
                        lookup_config=_const_lookup_config(),
                        lookup_database=_const_lookup_database(),
                    ),
                )

    def test_own_network_only_drops_the_consumer_networks(self):
        registry = {
            "qdrant": {
                "role": "svc-db-qdrant",
                "entity_name": "qdrant",
                "overlay": {"modes": ["compose"], "topology": "shared_net"},
            },
            "moodle": {
                "role": "web-app-moodle",
                "entity_name": "moodle",
                "overlay": {"modes": ["compose"], "topology": "shared_net"},
            },
        }
        lookup_config = _const_lookup_config(
            **{"services.moodle.enabled": True, "services.moodle.shared": True}
        )
        full = render_container_networks(
            application_id="svc-db-qdrant",
            deployment_mode="compose",
            registry=registry,
            entity_name=_entity_name,
            lookup_config=lookup_config,
            lookup_database=_const_lookup_database(),
        )
        restricted = render_container_networks(
            application_id="svc-db-qdrant",
            deployment_mode="compose",
            registry=registry,
            entity_name=_entity_name,
            lookup_config=lookup_config,
            lookup_database=_const_lookup_database(),
            own_network_only=True,
            provider_self_alias=False,
        )
        self.assertIn("moodle:", full)
        self.assertIn("qdrant:", restricted)
        self.assertNotIn("moodle:", restricted)
        self.assertNotIn("aliases:", restricted)

    def test_own_network_only_emits_nothing_without_an_attachment(self):
        rendered = render_container_networks(
            application_id="web-app-prometheus",
            deployment_mode="compose",
            registry={},
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
            own_network_only=True,
        )
        self.assertEqual(
            rendered,
            "",
            "a bare 'networks:' key is not a list and compose refuses the file",
        )

    def _proxied_sidecar(self, deployment_mode, **kwargs):
        registry = {
            "openresty": {
                "role": "svc-prx-openresty",
                "entity_name": "openresty",
                "overlay": {
                    "modes": ["swarm"],
                    "topology": "shared_net",
                    "consumer": {"kind": "web_facing"},
                },
            },
            "loki": {
                "role": "web-svc-loki",
                "entity_name": "loki",
                "overlay": {"modes": ["compose", "swarm"], "topology": "shared_net"},
            },
            "seaweedfs": {
                "role": "web-svc-seaweedfs",
                "entity_name": "seaweedfs",
                "overlay": {"modes": ["compose", "swarm"], "topology": "shared_net"},
            },
        }
        return render_container_networks(
            application_id="web-svc-loki",
            deployment_mode=deployment_mode,
            registry=registry,
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(
                **{
                    "services.seaweedfs.enabled": True,
                    "services.seaweedfs.shared": True,
                }
            ),
            lookup_database=_const_lookup_database(),
            own_network_only=True,
            provider_self_alias=False,
            **kwargs,
        )

    def test_reverse_proxy_keeps_the_proxy_network_under_own_network_only(self):
        rendered = self._proxied_sidecar("swarm", reverse_proxy=True)
        self.assertIn("loki:", rendered)
        self.assertIn("openresty:", rendered)
        self.assertNotIn("seaweedfs:", rendered)
        self.assertNotIn("aliases:", rendered)

    def test_negative_control_own_network_only_drops_the_proxy_network(self):
        self.assertNotIn("openresty:", self._proxied_sidecar("swarm"))

    def test_reverse_proxy_adds_nothing_where_the_proxy_has_no_overlay(self):
        self.assertEqual(
            self._proxied_sidecar("compose", reverse_proxy=True),
            self._proxied_sidecar("compose"),
        )

    def test_node_local_swarm_renders_bridge(self):
        rendered = render_compose_networks(
            application_id="svc-runner",
            deployment_mode="swarm",
            registry={},
            entity_name=lambda _role: "",
            lookup_config=_const_lookup_config(
                **{"networks.local.subnet": "10.0.0.0/24"}
            ),
            lookup_database=_const_lookup_database(),
            node_local=True,
        )
        self.assertNotIn("overlay", rendered)
        self.assertIn("driver: bridge", rendered)

    def test_empty_own_entity_compose_omits_name(self):
        rendered = render_compose_networks(
            application_id="svc-runner",
            deployment_mode="compose",
            registry={},
            entity_name=lambda _role: "",
            lookup_config=_const_lookup_config(
                **{"networks.local.subnet": "10.0.0.0/24"}
            ),
            lookup_database=_const_lookup_database(),
        )
        default = load_yaml_str(rendered)["networks"]["default"]
        self.assertEqual(default["driver"], "bridge")
        self.assertEqual(default["ipam"]["config"], [{"subnet": "10.0.0.0/24"}])
        self.assertNotIn("name", default)


class TestRenderSubnet6(unittest.TestCase):
    def _render(self, mode, subnet6, **config):
        return render_compose_networks(
            application_id="web-app-gitea",
            deployment_mode=mode,
            registry={},
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(**config),
            lookup_database=_const_lookup_database(),
            subnet6=subnet6,
        )

    def test_a_compose_bridge_renders_both_families(self):
        default = load_yaml_str(
            self._render(
                "compose",
                "fd3c:9a51:7e02:5::/64",
                **{"networks.local.subnet": "10.192.5.0/24"},
            )
        )["networks"]["default"]
        self.assertIs(default["enable_ipv6"], True)
        self.assertEqual(
            default["ipam"]["config"],
            [{"subnet": "10.192.5.0/24"}, {"subnet": "fd3c:9a51:7e02:5::/64"}],
        )

    def test_a_stack_overlay_ignores_the_subnet6_of_a_force_bridge_role(self):
        subnet = {"networks.local.subnet": "10.192.5.0/24"}
        self.assertEqual(
            self._render("swarm", "fd3c:9a51:7e02:5::/64", **subnet),
            self._render("swarm", "", **subnet),
        )

    def test_without_subnet6_the_network_stays_ipv4_only(self):
        for mode in ("compose", "swarm"):
            with self.subTest(mode=mode):
                rendered = self._render(
                    mode, "", **{"networks.local.subnet": "10.192.5.0/24"}
                )
                self.assertNotIn("enable_ipv6", rendered)
                self.assertEqual(rendered.count("- subnet:"), 1)

    def test_a_declared_subnet6_key_is_ignored(self):
        rendered = self._render(
            "compose",
            "",
            **{
                "networks.local.subnet": "10.192.5.0/24",
                "networks.local.subnet6": "fd3c:9a51:7e02:5::/64",
            },
        )
        self.assertNotIn("enable_ipv6", rendered)
        self.assertNotIn("fd3c", rendered)

    def test_subnet6_alone_renders_no_ipam(self):
        rendered = self._render("compose", "fd3c:9a51:7e02:5::/64")
        self.assertNotIn("enable_ipv6", rendered)
        self.assertNotIn("fd3c", rendered)


class TestRenderIpv6Off(unittest.TestCase):
    PROVIDER = "svc-db-postgres"
    CONSUMER = "web-app-matomo"
    REGISTRY: ClassVar[dict] = {
        "postgres": {
            "role": PROVIDER,
            "entity_name": "postgres",
            "overlay": {"modes": ["compose", "swarm"], "topology": "shared_net"},
        },
    }

    def _render(
        self, state, dual, *, mode="compose", subnet6_of=True, appended="", **extra
    ):
        calls = []

        def _subnet6_of(role, deployment_mode):
            calls.append((role, deployment_mode))
            return "fd3c:9a51:7e02:5::/64" if role in dual else ""

        rendered = render_container_networks(
            application_id=self.CONSUMER,
            deployment_mode=mode,
            registry=self.REGISTRY,
            entity_name=_entity_name,
            lookup_config=_role_lookup_config(
                {self.CONSUMER: {STATE_PATH: state}},
                **{"services.postgres.enabled": True, "services.postgres.shared": True},
            ),
            lookup_database=_const_lookup_database(),
            subnet6_of=_subnet6_of if subnet6_of else None,
            **extra,
        )
        return load_yaml_str(rendered + appended), calls

    def test_a_network_that_a_template_appends_joins_the_networks(self):
        internal = {"internal": "sandbox", "egress": True, "reach": ("postgres",)}
        for extra in ({}, internal):
            with self.subTest(extra=extra):
                service, _ = self._render(
                    "pending", {self.PROVIDER}, appended="\n  taiga:\n", **extra
                )
                self.assertEqual(service["sysctls"], {IPV6_OFF_SYSCTL: "1"})
                self.assertIn("taiga", service["networks"])

    def test_an_unverified_role_on_a_dual_stack_network_keeps_ipv6_off(self):
        for state in ("pending", "unsupported", ""):
            with self.subTest(state=state):
                service, _ = self._render(state, {self.PROVIDER})
                self.assertEqual(service["sysctls"], {IPV6_OFF_SYSCTL: "1"})
                self.assertEqual(
                    service["networks"]["postgres"]["driver_opts"], ENDPOINT_IPV6_OFF
                )
                self.assertNotIn("driver_opts", service["networks"]["default"] or {})

    def test_the_endpoint_setting_keeps_the_rest_of_the_attachment(self):
        dual = {self.PROVIDER, self.CONSUMER}
        with_ipv6, _ = self._render("pending", set(), aliases=["extra"])
        without, _ = self._render("pending", dual, aliases=["extra"])
        self.assertEqual(
            without["networks"],
            {
                name: {**(attachment or {}), "driver_opts": ENDPOINT_IPV6_OFF}
                for name, attachment in with_ipv6["networks"].items()
            },
        )

    def test_a_verified_role_keeps_ipv6_on(self):
        service, calls = self._render("verified", {self.PROVIDER})
        self.assertNotIn("sysctls", service)
        self.assertNotIn("driver_opts", service["networks"]["postgres"])
        self.assertEqual(calls, [])

    def test_an_unverified_role_on_ipv4_networks_renders_no_sysctls(self):
        service, _ = self._render("pending", set())
        self.assertNotIn("sysctls", service)

    def test_its_own_default_network_counts_as_joined(self):
        service, _ = self._render("pending", {self.CONSUMER})
        self.assertEqual(service["sysctls"], {IPV6_OFF_SYSCTL: "1"})

    def test_without_subnet6_of_nothing_is_added(self):
        service, _ = self._render("pending", {self.PROVIDER}, subnet6_of=False)
        self.assertNotIn("sysctls", service)

    def test_a_node_local_service_asks_in_compose_mode(self):
        _, calls = self._render(
            "pending", {self.PROVIDER}, mode="swarm", node_local=True
        )
        self.assertEqual({mode for _, mode in calls}, {"compose"})

    def test_a_swarm_service_asks_in_swarm_mode(self):
        _, calls = self._render("pending", set(), mode="swarm")
        self.assertEqual({mode for _, mode in calls}, {"swarm"})


if __name__ == "__main__":
    unittest.main()
