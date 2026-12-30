from __future__ import annotations

import unittest

from tests.integration.scripts.github.runner._sysctl import run_with_sysctl
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "runner" / "reserve_compose_ports.sh"
COMPOSE = PROJECT_ROOT / "compose.yml"
KEY = "net.ipv4.ip_local_reserved_ports"


def published() -> set[str]:
    """
    Returns:
        Every host port or port range compose.yml publishes.
    """
    services = load_yaml_any(str(COMPOSE))["services"].values()
    mappings = [port for service in services for port in service.get("ports", ())]
    return {mapping.rsplit(":", 2)[1] for mapping in mappings}


class TestReserveComposePorts(unittest.TestCase):
    def test_every_published_port_of_the_stack_is_reserved(self) -> None:
        done, calls, (write,) = run_with_sysctl(SCRIPT, COMPOSE, {KEY: ""})
        self.assertEqual(done.returncode, 0, done.stderr)
        key, ports = write.split("=")
        self.assertEqual((key, set(ports.split(","))), (KEY, published()))
        self.assertEqual(calls, [f"sysctl -w {write}"])

    def test_ports_reserved_before_stay_reserved(self) -> None:
        _, _, writes = run_with_sysctl(
            SCRIPT,
            """ports:
  - "${IP:?set}:9000-9002:9000-9002/udp"
  - "${IP:?set}:80:8080"
  - "${IP:?set}:9000:22"
""",
            {KEY: "7000,7100-7110"},
        )
        self.assertEqual(writes, [f"{KEY}=7000,7100-7110,80,9000,9000-9002"])

    def test_a_file_without_a_published_port_fails_loudly(self) -> None:
        done, calls, _ = run_with_sysctl(SCRIPT, "services: {}\n", {KEY: ""})
        self.assertEqual(done.returncode, 1)
        self.assertIn("publishes no host port", done.stderr)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
