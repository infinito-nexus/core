# covers: roles/web-svc-seaweedfs/** tests/integration/infrastructure/kubernetes/** utils/** group_vars/** plugins/**

from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes._render import (
    ROLES,
    _templar,
    _text,
)
from utils.modes import COMPOSE, KUBERNETES, SWARM

STORE = "web-svc-seaweedfs"
WAYS = (
    "SEAWEEDFS_TEST_LOCAL_URL",
    "SEAWEEDFS_TEST_LOOPBACK_URL",
    "SEAWEEDFS_TEST_POD",
    "SEAWEEDFS_TEST_SWARM_SERVICE",
)


def _ways(mode: str) -> dict[str, str]:
    templar = _templar(STORE, 0, mode)
    templar.available_variables = {
        **templar.available_variables,
        "CLI_LOCAL_CID": "a-container",
    }
    text = _text(templar, ROLES / STORE / "templates/test.env.j2")
    lines = (line.partition("=") for line in text.splitlines())
    return {name: value for name, _, value in lines if name in WAYS}


class TestProbeEnvModes(unittest.TestCase):
    def test_a_pod_is_named_by_its_role(self) -> None:
        ways = _ways(KUBERNETES)
        self.assertEqual(
            {"SEAWEEDFS_TEST_LOOPBACK_URL", "SEAWEEDFS_TEST_POD"}, set(ways)
        )
        self.assertEqual(STORE, ways["SEAWEEDFS_TEST_POD"].partition("/")[0])

    def test_swarm_names_its_service(self) -> None:
        self.assertEqual(
            {"SEAWEEDFS_TEST_LOOPBACK_URL", "SEAWEEDFS_TEST_SWARM_SERVICE"},
            set(_ways(SWARM)),
        )

    def test_compose_names_the_published_port(self) -> None:
        self.assertEqual({"SEAWEEDFS_TEST_LOCAL_URL"}, set(_ways(COMPOSE)))


if __name__ == "__main__":
    unittest.main()
