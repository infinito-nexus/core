# covers: roles/svc-db-rabbitmq/meta/services.yml roles/web-app-taiga/meta/services.yml
"""The background worker counts as healthy only while it holds its broker."""

from __future__ import annotations

import functools
import operator
import socket
import subprocess
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLES = PROJECT_ROOT / "roles"


def services(role: str) -> dict:
    return load_yaml_any(str(ROLES / role / ROLE_FILE_META_SERVICES))


def lookup(_plugin: str, role: str, path: str) -> int:
    return functools.reduce(operator.getitem, path.split(".")[1:], services(role))


AMQP = services("svc-db-rabbitmq")["rabbitmq"]["ports"]["internal"]["rabbitmq"]


def healthy(port: int) -> bool:
    """
    Args:
        port: the port the broker of this test listens on instead of its own,
            so that a broker this machine runs is not counted.

    Returns:
        Whether the check of the worker passes.
    """
    _, command = services("web-app-taiga")["async"]["healthcheck"]["test"]
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    rendered = environment.from_string(command).render(lookup=lookup)
    return (
        subprocess.run(
            ["sh", "-c", rendered.replace(f"{AMQP:04X}", f"{port:04X}")],
            capture_output=True,
            check=False,
        ).returncode
        == 0
    )


class TestWorkerHealth(unittest.TestCase):
    def setUp(self) -> None:
        self.broker = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(self.broker.close)
        self.port = self.broker.getsockname()[1]

    def test_a_worker_that_holds_its_broker_is_healthy(self) -> None:
        with socket.create_connection(("127.0.0.1", self.port)):
            self.assertTrue(healthy(self.port))

    def test_a_worker_without_its_broker_is_not(self) -> None:
        self.assertFalse(healthy(self.port))

    def test_a_worker_whose_broker_left_is_not(self) -> None:
        with socket.create_connection(("127.0.0.1", self.port)):
            answer, _ = self.broker.accept()
            answer.close()
            self.assertFalse(healthy(self.port))


if __name__ == "__main__":
    unittest.main()
