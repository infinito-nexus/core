from __future__ import annotations

import importlib
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

_unit = importlib.import_module(
    "tests.unit.python.roles.svc-ai-agent-orchestrator.test_socket_proxy"
)
ROLE = _unit.ROLE

VOLUMES = ROLE / ROLE_FILE_META_VOLUMES
HOST_SOCKET = "/var/run/docker.sock"


def _host_socket_services(volumes: str) -> set[str]:
    """Args:
        volumes: text of the role's volumes file.

    Returns:
        Every service the host's engine socket is mounted into.
    """
    return {
        mount["service"]
        for volume in load_yaml_str(volumes).values()
        if volume.get("source") == HOST_SOCKET
        for mount in volume["mounts"]
    }


class TestSocketProxyIsReadOnly(unittest.TestCase):
    def setUp(self) -> None:
        self.volumes = read_text(str(VOLUMES))

    def test_only_the_proxy_mounts_the_host_engine_socket(self) -> None:
        self.assertEqual(_host_socket_services(self.volumes), {"socket-proxy"})

    def test_a_host_socket_in_the_orchestrator_is_reported(self) -> None:
        planted = self.volumes.replace(
            "    - service: socket-proxy\n      target: /var/run/docker.sock",
            "    - service: socket-proxy\n      target: /var/run/docker.sock\n"
            "    - service: agent-orchestrator\n      target: /var/run/docker.sock",
        )
        self.assertIn("agent-orchestrator", _host_socket_services(planted))


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
