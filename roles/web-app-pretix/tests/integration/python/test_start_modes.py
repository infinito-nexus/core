# covers: roles/web-app-pretix/** roles/sys-svc-compose/templates/** roles/sys-svc-container/templates/** tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/** roles/web-app-pretix/tests/integration/python/** plugins/** utils/** group_vars/**
from __future__ import annotations

import unittest
from pathlib import Path

from tests.integration.infrastructure.kubernetes import _render
from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-pretix"
SERVICE = "pretix"
IMAGE_ENTRYPOINT = ["pretix"]


def _command(mode: str) -> list[str]:
    """
    Args:
        mode: the deployment mode.

    Returns:
        What the container starts there, by the rendered compose file.
    """
    text = _render.templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, mode)
    service = load_yaml_str(text)["services"][SERVICE]
    return [
        *service.get("entrypoint", IMAGE_ENTRYPOINT),
        *service.get("command", ()),
    ]


class TestStartModes(StartCase, unittest.TestCase):
    role = ROLE
    service = SERVICE
    env = "templates/env.j2"
    tools = Path(__file__).parent / "fixtures" / "programs"

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.command = _command(KUBERNETES)

    @unprivileged
    def test_a_pod_migrates_and_serves_without_root(self) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout, "serves\n")

    @unprivileged
    def test_a_pod_whose_migration_fails_serves_nothing(self) -> None:
        self.given = {**self.given, "MIGRATION_STATUS": "1"}
        _, done = self.start()
        self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)

    def test_compose_and_swarm_leave_the_start_to_the_image(self) -> None:
        for mode in (COMPOSE, SWARM):
            with self.subTest(mode):
                self.assertEqual(_command(mode), [*IMAGE_ENTRYPOINT, "all"])


if __name__ == "__main__":
    unittest.main()
