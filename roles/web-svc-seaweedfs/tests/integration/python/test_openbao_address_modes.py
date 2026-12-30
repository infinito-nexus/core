# covers: roles/web-svc-seaweedfs/** roles/web-app-openbao/** roles/sys-svc-compose/** tests/integration/infrastructure/kubernetes/** utils/** group_vars/** plugins/**

from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes._render import (
    ROLES,
    _templar,
    _trusted,
    templated,
)
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

STORE = "web-svc-seaweedfs"
VAULT = "web-app-openbao"
KEYS = ROLES / STORE / "tasks/utils/workspace/keys.yml"


def _target(mode: str) -> dict[str, str]:
    resolve = next(
        task["vars"]
        for task in load_yaml_any(str(KEYS))
        if "resolve_service_key" in task.get("vars", {})
    )
    return _templar(STORE, 0, mode).template(_trusted(resolve))


def _services(mode: str) -> dict[str, dict]:
    text = templated(VAULT, ROLE_FILE_TEMPL_COMPOSE, mode)
    return load_yaml_str(text)["services"]


class TestOpenbaoAddressModes(unittest.TestCase):
    def test_the_pods_are_named_by_a_service_of_the_other_role(self) -> None:
        name = _target(KUBERNETES)["resolve_service_name"]
        service, role, _ = name.split(".")
        self.assertEqual(VAULT, role)
        self.assertIn(service, _services(KUBERNETES))

    def test_compose_names_a_container_of_the_other_role(self) -> None:
        target = _target(COMPOSE)
        self.assertEqual("", target["resolve_service_name"])
        self.assertIn(
            target["resolve_compose_cid"],
            [service.get("container_name") for service in _services(COMPOSE).values()],
        )

    def test_swarm_names_a_service_of_the_other_role(self) -> None:
        name = _target(SWARM)["resolve_service_name"]
        self.assertIn(name.partition("_")[2], _services(SWARM))


if __name__ == "__main__":
    unittest.main()
