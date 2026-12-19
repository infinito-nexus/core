from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from cli.administration.deploy.development.stack import infra_compose_argv
from utils.cache.files import PROJECT_ROOT
from utils.infra import LOOPBACK

IMAGE_KEY = "INFINITO_IMAGE"
CI_CONTEXT = (
    "GITHUB_ACTIONS",
    "ACT",
    "VIRTUAL_ENV",
    "GITHUB_REPOSITORY",
    "GITHUB_REPOSITORY_OWNER",
)


def _environ() -> dict[str, str]:
    """
    Returns:
        The process environment without INFINITO_* and CI context variables.
    """
    return {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("INFINITO_") and key not in CI_CONTEXT
    }


def _run(argv: list[str], environ: dict[str, str]) -> str:
    """
    Args:
        argv: the command.
        environ: its environment.

    Returns:
        Its stdout; a failure raises with its stderr.
    """
    result = subprocess.run(
        argv,
        env=environ,
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode != 0:
        raise AssertionError(f"{' '.join(argv)} failed:\n{result.stderr}")
    return result.stdout


def published_ports(argv: list[str], environ: dict[str, str]) -> dict[str, list]:
    """
    Args:
        argv: a ``docker compose`` call up to its subcommand.
        environ: the environment its interpolation reads.

    Returns:
        The published ports of every service, as ``docker compose config``
        renders them.
    """
    services = json.loads(_run([*argv, "config", "--format", "json"], environ))
    return {
        name: service.get("ports", []) for name, service in services["services"].items()
    }


def open_ports(ports: dict[str, list]) -> list[str]:
    """
    Args:
        ports: what ``published_ports`` returns.

    Returns:
        ``<service> <host_ip>:<published>`` for every port that does not bind
        the loopback address.
    """
    return sorted(
        f"{service} {port.get('host_ip', '')}:{port.get('published', '')}"
        for service, entries in ports.items()
        for port in entries
        if port.get("host_ip") != LOOPBACK
    )


class TestTheInfraStackPublishesOnLoopbackOnly(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.root = Path(scratch.name)
        cls.env_file = cls.root / ".env"
        _run(
            [sys.executable, "-m", "cli.meta.env", "--output", str(cls.env_file)],
            _environ(),
        )
        cls.environ = {**_environ(), IMAGE_KEY: "infinito:render"}

    def test_every_published_port_binds_the_loopback_address(self) -> None:
        argv = [
            *infra_compose_argv(PROJECT_ROOT, []),
            "--env-file",
            str(self.env_file),
        ]
        ports = published_ports(argv, self.environ)
        self.assertTrue(
            any(ports.values()),
            "the infra render publishes no port, so the loopback check would pass vacuously",
        )
        self.assertEqual(open_ports(ports), [])

    def test_a_port_on_every_interface_is_caught(self) -> None:
        fixture = self.root / "compose.json"
        runner = {
            "image": "busybox",
            "ports": [f"{LOOPBACK}:8081:8081", "0.0.0.0:8082:8082", "8083:8083"],
        }
        fixture.write_text(
            json.dumps({"services": {"runner": runner}}), encoding="utf-8"
        )
        argv = ["docker", "compose", "-p", "fixture", "-f", str(fixture)]
        self.assertEqual(
            open_ports(published_ports(argv, self.environ)),
            ["runner 0.0.0.0:8082", "runner :8083"],
        )


if __name__ == "__main__":
    unittest.main()
