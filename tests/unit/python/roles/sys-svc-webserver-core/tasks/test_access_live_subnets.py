from __future__ import annotations

import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from ansible.plugins.test.core import TestModule as CoreTests
from jinja2.nativetypes import NativeEnvironment

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

TASKS = load_yaml_any(
    str(
        PROJECT_ROOT
        / "roles/sys-svc-webserver-core/tasks/utils/access/live_subnets.yml"
    )
)
GWBRIDGE = "172.18.0.0/16"
OVERLAYS = ("10.0.1.0/24", "10.0.2.0/24")
PROBE = f"{GWBRIDGE} \n{OVERLAYS[0]} \n{OVERLAYS[1]} \n"


def task(name_prefix: str) -> dict:
    (found,) = [entry for entry in TASKS if entry["name"].startswith(name_prefix)]
    return found


def facts(stdout: str, swarm: bool = True) -> dict:
    """
    Args:
        stdout: what the live subnet probe printed.
        swarm: whether the deploy runs in swarm.
    """
    environment = NativeEnvironment()
    environment.filters.update(CoreFilters().filters())
    environment.filters["bool"] = bool
    environment.tests.update(CoreTests().tests())
    play = {
        "IS_SWARM_MODE": swarm,
        "access_live_subnets_probe": {
            "stdout": stdout,
            "stdout_lines": stdout.splitlines(),
        },
    }
    return {
        key: environment.from_string(expression).render(**play)
        for key, expression in task("🧮")["ansible.builtin.set_fact"].items()
    }


def refuses(subnets: list[str]) -> bool:
    """
    Args:
        subnets: ACCESS_GWBRIDGE_SUBNETS.

    Returns:
        Whether the guard task fails a swarm onion deploy for these subnets.
    """
    environment = NativeEnvironment()
    condition = task("🚫")["ansible.builtin.assert"]["that"]
    return not environment.from_string("{{ " + condition + " }}").render(
        ACCESS_GWBRIDGE_SUBNETS=subnets
    )


class TestAccessLiveSubnets(unittest.TestCase):
    def test_only_the_gwbridge_line_marks_onion_arrivals(self) -> None:
        found = facts(PROBE)
        self.assertEqual(found["ACCESS_GWBRIDGE_SUBNETS"], [GWBRIDGE])
        self.assertEqual(
            sorted(found["ACCESS_DOCKER_LIVE_SUBNETS"]), sorted([GWBRIDGE, *OVERLAYS])
        )

    def test_compose_reads_nothing(self) -> None:
        self.assertEqual(facts(PROBE, swarm=False)["ACCESS_GWBRIDGE_SUBNETS"], [])

    def test_a_swarm_onion_deploy_without_the_gwbridge_fails_closed(self) -> None:
        self.assertTrue(refuses(facts("")["ACCESS_GWBRIDGE_SUBNETS"]))
        self.assertFalse(refuses(facts(PROBE)["ACCESS_GWBRIDGE_SUBNETS"]))


if __name__ == "__main__":
    unittest.main()
