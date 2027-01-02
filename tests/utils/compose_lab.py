"""Real services for a test, started with Docker Compose in the versions the roles pin."""

from __future__ import annotations

import os
import re
import secrets
import subprocess
import time
from typing import TYPE_CHECKING

import requests

from tests.external.roles.test_e2e_playwright_spec_secrets_masked import (
    PULL_SECONDS,
    fetch,
)
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

if TYPE_CHECKING:
    import unittest
    from pathlib import Path

WAIT_SECONDS = 240
IMAGE = re.compile(r"^LAB_[A-Z]+_IMAGE$")


def service(role: str, name: str) -> dict:
    """
    Args:
        role: a role name.
        name: a service of its ``meta/services.yml``.
    """
    return load_yaml(str(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES))[name]


def image(role: str, name: str) -> str:
    """
    Args:
        role: a role name.
        name: a service of its ``meta/services.yml``.

    Returns:
        The image that service pins.
    """
    pinned = service(role, name)
    return f"{pinned['image']}:{pinned['version']}"


class Stack:
    """
    Args:
        folder: a directory for the files Docker Compose reads.
    """

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.project = f"lab-{secrets.token_hex(4)}"
        self.files: list[Path] = []
        self.values: dict[str, str] = {}

    def add(self, *files: Path, **values: str) -> None:
        """
        Args:
            files: further Compose files.
            values: what they interpolate; ``LAB_<NAME>_IMAGE`` names an image.
        """
        self.files += files
        self.values |= values

    def pull(self, case: unittest.TestCase) -> None:
        """
        Args:
            case: skipped while the registry of a missing image is out of reach.
        """
        for reference in sorted({v for k, v in self.values.items() if IMAGE.match(k)}):
            held = subprocess.run(
                ["docker", "image", "inspect", reference],
                capture_output=True,
                check=False,
            )
            if held.returncode:
                argv = ["docker", "pull", "--quiet", reference]
                fetch(case, argv, PULL_SECONDS, reference)

    def compose(self, *argv: str) -> str:
        """
        Args:
            argv: a command of Docker Compose for this stack.

        Returns:
            What it printed.
        """
        files = [part for path in self.files for part in ("--file", str(path))]
        done = subprocess.run(
            [
                *("docker", "compose", "--project-name", self.project, *files),
                *("--project-directory", str(self.folder), "--profile", "*", *argv),
            ],
            env={**os.environ, **self.values},
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode:
            raise AssertionError(f"docker compose {argv[0]}: {done.stderr[-2000:]}")
        return done.stdout

    def url(self, name: str, port: int) -> str:
        """
        Args:
            name: a service of the stack.
            port: a port of its container.

        Returns:
            Where the test reaches it.
        """
        return f"http://{self.compose('port', name, str(port)).strip()}"

    def gateway(self) -> str:
        """
        Returns:
            The address of this machine for the containers of the stack.
        """
        field = "{{(index .IPAM.Config 0).Gateway}}"
        network = f"{self.project}_default"
        return subprocess.run(
            ["docker", "network", "inspect", network, "--format", field],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def start(self, name: str, port: int, path: str) -> None:
        """
        Args:
            name: the service to start with what it depends on.
            port: a port of its container.
            path: what it answers once it is ready.
        """
        self.compose("up", "--detach", name)
        self.await_answer(name, port, path)

    def restart(self, name: str, port: int, path: str) -> None:
        """
        Args:
            name: the service to restart the way Docker does.
            port: a port of its container.
            path: what it answers once it is ready.
        """
        self.compose("restart", name)
        self.await_answer(name, port, path)

    def await_answer(self, name: str, port: int, path: str) -> None:
        """
        Args:
            name: a service of the stack.
            port: a port of its container.
            path: what it answers once it is ready.
        """

        def answers() -> bool:
            try:
                return requests.get(self.url(name, port) + path, timeout=5).ok
            except (requests.RequestException, AssertionError):
                return False

        self.until(answers, f"an answer of {name}")

    def until(self, ready, what: str) -> None:
        """
        Args:
            ready: tells whether ``what`` came true.
            what: the state to wait for.
        """
        end = time.monotonic() + WAIT_SECONDS
        while not ready():
            if time.monotonic() > end:
                raise AssertionError(f"{what} did not happen within {WAIT_SECONDS} s")
            time.sleep(0.3)

    def log(self, name: str) -> str:
        """
        Args:
            name: a service of the stack.

        Returns:
            What it printed.
        """
        lines = self.compose("logs", "--no-log-prefix", "--no-color", name)
        return re.sub(r"\x1b\[[0-9;]*m", "", lines)

    def stop(self) -> None:
        self.compose("down", "--volumes", "--timeout", "3")
