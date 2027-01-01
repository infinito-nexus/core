# covers: roles/svc-ai-agent-broker/** roles/svc-ai-agent-orchestrator/** roles/sys-svc-compose/templates/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**
from __future__ import annotations

import unittest

from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

from ._render import templated

SERVICES = {
    "svc-ai-agent-broker": "agent-broker",
    "svc-ai-agent-orchestrator": "agent-orchestrator",
}
PROXY = "socket-proxy"
ENGINE = ("docker.sock", "engine.sock", "engine_socket", PROXY)


class TestAgentsWithoutEngine(unittest.TestCase):
    def test_no_pod_mounts_a_socket_or_waits_for_one(self) -> None:
        for role, service in SERVICES.items():
            with self.subTest(role):
                text = templated(role, ROLE_FILE_TEMPL_COMPOSE, KUBERNETES)
                services = load_yaml_str(text)["services"]
                self.assertIn(service, services)
                for name in ENGINE:
                    self.assertNotIn(name, str(services))

    def test_compose_and_swarm_read_the_engine_through_the_proxy(self) -> None:
        for role, service in SERVICES.items():
            for mode in (COMPOSE, SWARM):
                with self.subTest(role=role, mode=mode):
                    model = load_yaml_str(
                        templated(role, ROLE_FILE_TEMPL_COMPOSE, mode)
                    )
                    self.assertIn(PROXY, model["services"])
                    self.assertIn("engine_socket", str(model["services"][service]))


if __name__ == "__main__":
    unittest.main()
