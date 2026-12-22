from __future__ import annotations

import copy
import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

_ROLE = PROJECT_ROOT / "roles" / "svc-ai-robot"


def violations(services: dict, robot_vars: dict) -> list[str]:
    """Args:
        services: the parsed ``meta/services.yml`` of svc-ai-robot.
        robot_vars: the parsed ``vars/main.yml`` of svc-ai-robot.

    Returns:
        One message per broken rule, empty when the default is the strictest flavor.
    """
    flavors = robot_vars.get("ROBOT_ISOLATION_FLAVORS") or []
    default = (services.get("robot") or {}).get("isolation")
    if not flavors:
        return ["ROBOT_ISOLATION_FLAVORS lists no flavor"]
    if default != flavors[0]:
        return [
            (
                f"services.robot.isolation defaults to {default!r}, but the strictest "
                f"flavor of ROBOT_ISOLATION_FLAVORS is {flavors[0]!r}"
            )
        ]
    return []


class TestRobotIsolationDefault(unittest.TestCase):
    def setUp(self) -> None:
        self.services = load_yaml_any(
            str(_ROLE / ROLE_FILE_META_SERVICES), default_if_missing={}
        )
        self.robot_vars = load_yaml_any(
            str(_ROLE / ROLE_FILE_VARS_MAIN), default_if_missing={}
        )

    def test_the_default_flavor_is_the_strictest(self) -> None:
        self.assertEqual([], violations(self.services, self.robot_vars))

    def test_a_docker_default_is_reported(self) -> None:
        services = copy.deepcopy(self.services)
        services["robot"]["isolation"] = "docker"
        self.assertTrue(violations(services, self.robot_vars))


if __name__ == "__main__":
    unittest.main()
