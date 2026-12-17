from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "routine"
    / "backup"
    / "04_stack"
    / "consumers.sh"
)
STUB = """#!/usr/bin/env bash
case "$1 $2" in
"network ls") cat "${STUB_DIR}/nets" ;;
"service ls") cut -d' ' -f1 "${STUB_DIR}/services" ;;
"service inspect") cut -d' ' -f2- "${STUB_DIR}/services" ;;
*) exit 2 ;;
esac
"""
OWN_NET = "a" * 25
OTHER_NET = "b" * 25


class TestBackupConsumers(unittest.TestCase):
    def _consumers(self, nets: tuple[str, ...], services: tuple[str, ...]) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            stub_dir = Path(tmp)
            (stub_dir / "nets").write_text("".join(f"{net}\n" for net in nets))
            (stub_dir / "services").write_text(
                "".join(
                    f"svc{index} {line}\n" for index, line in enumerate(services)
                )
            )
            docker = stub_dir / "docker"
            docker.write_text(STUB)
            docker.chmod(0o755)
            env = dict(os.environ)
            env.update(STUB_DIR=tmp, PATH=f"{tmp}:{env['PATH']}", BASH_ENV="")
            proc = subprocess.run(
                ["bash", str(SCRIPT), "n8n"],
                env=env,
                capture_output=True,
                text=True,
                check=True,
            )
            return proc.stdout.split()

    def test_stacks_on_the_shared_network_are_listed_once(self) -> None:
        services = (
            f"n8n {OWN_NET}",
            f"hermes {OTHER_NET} {OWN_NET}",
            f"hermes {OWN_NET}",
            f"openclaw {OWN_NET} {OTHER_NET}",
        )
        self.assertEqual(self._consumers((OWN_NET,), services), ["hermes", "openclaw"])

    def test_the_stack_itself_and_unrelated_stacks_are_not_listed(self) -> None:
        services = (f"n8n {OWN_NET}", f"keycloak {OTHER_NET}")
        self.assertEqual(self._consumers((OWN_NET,), services), [])

    def test_services_outside_any_stack_are_not_listed(self) -> None:
        services = (f" {OTHER_NET} {OWN_NET} ",)
        self.assertEqual(self._consumers((OWN_NET,), services), [])

    def test_nothing_is_listed_when_the_stack_owns_no_network(self) -> None:
        self.assertEqual(self._consumers((), (f"hermes {OWN_NET}",)), [])


if __name__ == "__main__":
    unittest.main()
