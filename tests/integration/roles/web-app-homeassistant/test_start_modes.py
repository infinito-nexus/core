# covers: roles/web-app-homeassistant/** roles/sys-svc-compose/templates/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes import _render
from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-homeassistant"
SERVICE = "homeassistant"


def _service(mode: str) -> dict:
    text = _render.templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, mode)
    return load_yaml_str(text)["services"][SERVICE]


def _state_folder(service: dict) -> str:
    """
    Args:
        service: the hub in a rendered compose document.

    Returns:
        Where the volume with the state of the hub is mounted.
    """
    (mount,) = (item for item in service["volumes"] if "homeassistant_config" in item)
    return mount.split(":")[1]


class TestStartModes(unittest.TestCase):
    def test_a_pod_starts_the_hub_itself_on_the_folder_of_its_volume(self) -> None:
        service = _service(KUBERNETES)
        python, *arguments = service["command"]
        self.assertTrue(python.endswith("/python3"), python)
        self.assertEqual(["-m", SERVICE, "--config", _state_folder(service)], arguments)

    def test_compose_and_swarm_leave_the_start_to_the_image(self) -> None:
        for mode in (COMPOSE, SWARM):
            with self.subTest(mode):
                self.assertNotIn("command", _service(mode))


if __name__ == "__main__":
    unittest.main()
