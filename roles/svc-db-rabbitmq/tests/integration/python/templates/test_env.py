# covers: roles/svc-db-rabbitmq/** tests/integration/infrastructure/kubernetes/** utils/** group_vars/** plugins/** templates/** roles/**
from __future__ import annotations

import unittest
from pathlib import PurePosixPath

from tests.integration.infrastructure.kubernetes._render import render, templated
from utils.cache.yaml import load_yaml_str

NAME = "svc-db-rabbitmq"
SERVICE = "rabbitmq"
ENV = "templates/env.j2"


def _home(mode: str) -> str | None:
    """
    Args:
        mode: the deployment mode.

    Returns:
        The home the role gives the user of RabbitMQ, or None when it leaves the
        one of the image, which is the folder of the volume.
    """
    lines = templated(NAME, ENV, mode).splitlines()
    pairs = dict(line.split("=", 1) for line in lines if "=" in line)
    return pairs.get("HOME")


class TestHome(unittest.TestCase):
    def test_a_pod_keeps_the_cookie_off_the_volume(self) -> None:
        _role, _variant, result = render((NAME, 0))
        self.assertNotIn("error", result)
        home = _home("kubernetes")
        self.assertIsNotNone(home)
        self.assertIn(home, result["rights"][SERVICE].writable)
        mounts = load_yaml_str(result["text"])["services"][SERVICE]["volumes"]
        targets = [PurePosixPath(mount.split(":")[1]) for mount in mounts]
        self.assertTrue(targets)
        for target in targets:
            with self.subTest(target=target):
                self.assertFalse(PurePosixPath(home).is_relative_to(target))

    def test_compose_and_swarm_keep_the_home_of_the_image(self) -> None:
        for mode in ("compose", "swarm"):
            with self.subTest(mode):
                self.assertIsNone(_home(mode))


if __name__ == "__main__":
    unittest.main()
