# covers: roles/web-app-prometheus/** roles/web-app-prometheus/tests/unit/*/** utils/**
"""Only the roles that query Prometheus join its network."""

from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.networks.render import compute_external_network_roles
from utils.roles.mapping import ROLE_FILE_META_NETWORKS

APPLICATION_ID = "web-app-prometheus"
ROLES = PROJECT_ROOT / "roles"


def joins(role: str, settings: dict, mode: str = "compose") -> bool:
    """
    Args:
        role: the role that may use Prometheus.
        settings: its ``services.prometheus`` mapping.
        mode: compose, swarm or kubernetes.

    Returns:
        Whether it joins the network of Prometheus.
    """
    overlay = load_yaml_any(str(ROLES / APPLICATION_ID / ROLE_FILE_META_NETWORKS))[
        "overlay"
    ]
    registry = {
        "prometheus": {
            "role": APPLICATION_ID,
            "entity_name": "prometheus",
            "overlay": overlay,
        }
    }

    def config(app, path, default):
        section, _, key = path.rpartition(".")
        if app == role and section == "services.prometheus":
            return settings.get(key, default)
        return default

    return APPLICATION_ID in compute_external_network_roles(
        application_id=role,
        deployment_mode=mode,
        registry=registry,
        lookup_config=config,
        lookup_database=lambda _app, _key: "",
    )


class TestConsumers(unittest.TestCase):
    def test_a_role_that_queries_it_joins_in_every_mode(self) -> None:
        for mode in ("compose", "swarm", "kubernetes"):
            with self.subTest(mode):
                self.assertTrue(
                    joins("web-app-x", {"enabled": True, "reads": True}, mode)
                )

    def test_a_role_that_is_only_watched_stays_out(self) -> None:
        self.assertFalse(joins("web-app-x", {"enabled": True, "shared": True}))

    def test_a_role_without_prometheus_stays_out(self) -> None:
        self.assertFalse(joins("web-app-x", {"enabled": False, "reads": True}))


if __name__ == "__main__":
    unittest.main()
