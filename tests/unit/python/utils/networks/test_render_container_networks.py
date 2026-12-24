# covers: ansible.cfg
from __future__ import annotations

import unittest
from typing import ClassVar

from utils.cache.yaml import load_yaml_str
from utils.networks.kubernetes import CONSUMERS, PROVIDER
from utils.networks.render import (
    compute_external_network_roles,
    render_compose_networks,
    render_container_networks,
)

from ._render_helpers import _const_lookup_config, _const_lookup_database, _entity_name


class TestKubernetesNamesANetworkLikeItsRole(unittest.TestCase):
    REGISTRY: ClassVar = {
        name: {
            "role": role,
            "entity_name": name,
            "overlay": {
                "modes": modes,
                "topology": "shared_net",
                "consumer": {"kind": "services_flags", "key": name},
            },
        }
        for name, role, modes in (
            ("redis", "svc-db-redis", ["compose", "swarm"]),
            ("etcd", "svc-dcs-etcd", ["compose"]),
            ("gitea", "web-app-gitea", ["swarm"]),
        )
    }
    USES: ClassVar = {
        "web-app-gitea": ("redis", "etcd"),
        "web-app-taiga": ("gitea",),
        "web-app-odoo": ("redis",),
    }

    def shared(self, application_id):
        return {
            "application_id": application_id,
            "registry": self.REGISTRY,
            "lookup_config": lambda app, path, default: (
                path.split(".")[1] in self.USES.get(app, ()) or default
            ),
        }

    def test_the_provider_lists_the_roles_that_use_it(self):
        rendered = render_compose_networks(
            **self.arguments | self.shared("web-app-gitea"),
            roles=("web-app-taiga", "web-app-odoo", "web-app-gitea"),
        )
        self.assertEqual(
            {
                "default": {},
                "svc-db-redis": {PROVIDER: True},
                "web-app-gitea": {CONSUMERS: ["web-app-taiga"]},
            },
            load_yaml_str(rendered)["networks"],
        )

    def test_a_service_names_the_networks_it_joins(self):
        for options, joined in (
            ({}, {"svc-db-redis", "web-app-gitea"}),
            ({"own_network_only": True}, {"web-app-gitea"}),
            ({"roles_exclude": ["web-app-gitea"]}, {"svc-db-redis"}),
        ):
            with self.subTest(options=options):
                rendered = render_container_networks(
                    **self.arguments | self.shared("web-app-gitea"), **options
                )
                self.assertEqual(
                    {"default", *joined}, set(load_yaml_str(rendered)["networks"])
                )

    def setUp(self):
        self.arguments = {
            "application_id": "web-app-gitea",
            "deployment_mode": "kubernetes",
            "registry": {},
            "entity_name": _entity_name,
            "lookup_config": _const_lookup_config(),
            "lookup_database": _const_lookup_database(),
        }

    def test_the_pods_of_a_role_share_its_namespace(self):
        for render in (render_compose_networks, render_container_networks):
            with self.subTest(render=render.__name__):
                self.assertEqual(
                    load_yaml_str(render(**self.arguments)),
                    {"networks": {"default": {}}},
                )

    def test_a_network_without_a_counterpart_fails(self):
        for render, wish in (
            (render_compose_networks, {"internal": ("export",)}),
            (render_container_networks, {"internal": "export"}),
            (render_container_networks, {"serves": ("export",)}),
            (render_container_networks, {"aliases": ["api.example"]}),
        ):
            with (
                self.subTest(wish=wish),
                self.assertRaisesRegex(ValueError, "no counterpart in kubernetes"),
            ):
                render(**self.arguments, **wish)


class TestComputeExternalNetworkRoles(unittest.TestCase):
    def test_returns_consumer_provider_role(self):
        registry = {
            "redis": {
                "role": "svc-db-redis",
                "entity_name": "redis",
                "overlay": {
                    "modes": ["swarm"],
                    "topology": "shared_net",
                    "consumer": {"kind": "services_flags", "key": "redis"},
                },
            },
        }
        cfg = _const_lookup_config(
            **{"services.redis.enabled": True, "services.redis.shared": True}
        )
        roles = compute_external_network_roles(
            application_id="web-app-gitea",
            deployment_mode="swarm",
            registry=registry,
            lookup_config=cfg,
            lookup_database=_const_lookup_database(),
        )
        self.assertEqual(roles, ["svc-db-redis"])

    def test_matches_external_true_entries_in_rendered_compose(self):
        registry = {
            "redis": {
                "role": "svc-db-redis",
                "entity_name": "redis",
                "overlay": {
                    "modes": ["swarm"],
                    "topology": "shared_net",
                    "consumer": {"kind": "services_flags", "key": "redis"},
                },
            },
        }
        cfg = _const_lookup_config(
            **{"services.redis.enabled": True, "services.redis.shared": True}
        )
        rendered = render_compose_networks(
            application_id="web-app-gitea",
            deployment_mode="swarm",
            registry=registry,
            entity_name=_entity_name,
            lookup_config=cfg,
            lookup_database=_const_lookup_database(),
        )
        roles = compute_external_network_roles(
            application_id="web-app-gitea",
            deployment_mode="swarm",
            registry=registry,
            lookup_config=cfg,
            lookup_database=_const_lookup_database(),
        )
        self.assertIn("redis:\n    external: true", rendered)
        self.assertEqual([_entity_name(r) for r in roles], ["redis"])

    def test_own_default_net_provider_not_returned(self):
        registry = {
            "openresty": {
                "role": "svc-prx-openresty",
                "entity_name": "openresty",
                "overlay": {"modes": ["swarm"], "topology": "default_net"},
            },
        }
        roles = compute_external_network_roles(
            application_id="svc-prx-openresty",
            deployment_mode="swarm",
            registry=registry,
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
        )
        self.assertEqual(roles, [])


class TestRenderContainerNetworks(unittest.TestCase):
    def test_output_starts_with_leading_newline(self):
        registry = {
            "openresty": {
                "role": "svc-prx-openresty",
                "entity_name": "openresty",
                "overlay": {"modes": ["swarm"], "topology": "default_net"},
            },
        }
        rendered = render_container_networks(
            application_id="svc-prx-openresty",
            deployment_mode="swarm",
            registry=registry,
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
        )
        self.assertTrue(rendered.startswith("\n"))
        self.assertIn("networks:", rendered)

    def test_consumer_attach_uses_dict_empty(self):
        registry = {
            "ldap": {
                "role": "svc-db-openldap",
                "entity_name": "openldap",
                "provides": "ldap",
                "overlay": {"modes": ["swarm"], "topology": "shared_net"},
            },
        }
        rendered = render_container_networks(
            application_id="web-app-bookwyrm",
            deployment_mode="swarm",
            registry=registry,
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(
                **{"services.ldap.enabled": True, "services.ldap.shared": True}
            ),
            lookup_database=_const_lookup_database(),
        )
        self.assertIn("openldap:\n    {}", rendered)

    def test_provider_default_net_skips_self_attach_emits_alias_block(self):
        registry = {
            "openresty": {
                "role": "svc-prx-openresty",
                "entity_name": "openresty",
                "overlay": {"modes": ["swarm"], "topology": "default_net"},
            },
            "sso": {
                "role": "web-app-keycloak",
                "entity_name": "keycloak",
                "provides": "sso",
                "overlay": {
                    "modes": ["swarm"],
                    "proxy_resolvable": True,
                    "aliases": ["auth.example.com"],
                },
            },
        }
        rendered = render_container_networks(
            application_id="svc-prx-openresty",
            deployment_mode="swarm",
            registry=registry,
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
        )
        self.assertNotIn("openresty:\n", rendered)
        self.assertIn("default:", rendered)
        self.assertIn("- auth.example.com", rendered)

    def test_empty_registry_emits_only_default(self):
        rendered = render_container_networks(
            application_id="web-app-plain",
            deployment_mode="swarm",
            registry={},
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
        )
        self.assertEqual(rendered, "\nnetworks:\n  default:")

    def test_caller_aliases_land_on_the_default_network(self):
        rendered = render_container_networks(
            application_id="web-app-plain",
            deployment_mode="compose",
            registry={},
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
            aliases=["microblog.example.com", "video.example.com"],
        )
        self.assertEqual(
            rendered,
            "\nnetworks:\n  default:\n    aliases:\n"
            "      - microblog.example.com\n      - video.example.com",
        )

    def test_caller_aliases_follow_beacon_aliases_without_duplicates(self):
        registry = {
            "openresty": {
                "role": "svc-prx-openresty",
                "entity_name": "openresty",
                "overlay": {"modes": ["swarm"], "topology": "default_net"},
            },
            "sso": {
                "role": "web-app-keycloak",
                "entity_name": "keycloak",
                "provides": "sso",
                "overlay": {
                    "modes": ["swarm"],
                    "proxy_resolvable": True,
                    "aliases": ["auth.example.com"],
                },
            },
        }
        rendered = render_container_networks(
            application_id="svc-prx-openresty",
            deployment_mode="swarm",
            registry=registry,
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
            aliases=["auth.example.com", "extra.example.com"],
        )
        self.assertEqual(rendered.count("- auth.example.com"), 1)
        self.assertLess(
            rendered.index("- auth.example.com"),
            rendered.index("- extra.example.com"),
        )


class TestRenderEncryption(unittest.TestCase):
    def test_swarm_encrypted_false_emits_lowercase_quoted_literal(self):
        rendered = render_compose_networks(
            application_id="web-app-x",
            deployment_mode="swarm",
            registry={},
            entity_name=_entity_name,
            lookup_config=_const_lookup_config(),
            lookup_database=_const_lookup_database(),
            swarm_encrypted=False,
        )
        default = load_yaml_str(rendered)["networks"]["default"]
        self.assertEqual(default["driver_opts"]["encrypted"], "false")


if __name__ == "__main__":
    unittest.main()
