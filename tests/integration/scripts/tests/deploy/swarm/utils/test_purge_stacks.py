"""The swarm round purge removes the nginx vhosts of every stack it removes.

``purge_stacks.sh`` runs between the variant rounds of the swarm matrix. It
removed each prior-round stack and its volumes but left the vhost files on the
stack host, so a round that did not redeploy an app kept serving its vhost with
no upstream. ``hlth-csp`` probes every vhost file it finds, got HTTP 502 for
the dropped apps and failed round 2 of every in-place job in failover suite run
46216732607. Pinned here: the vhost candidates of a removed web stack are
deleted on the manager, a stack without a domain triggers no removal, and a
helper failure stops the purge instead of passing silently.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.domains.default_primary import default_domain_primary

PURGE = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "utils"
    / "clean"
    / "purge_stacks.sh"
)
SWARM_NAME = "purge-test"
SERVERS = Path("/etc/nginx/conf.d/servers")
FIXTURES = Path(__file__).with_name("fixtures")
DOCKER = FIXTURES / "call_logging_docker_stub.sh"
INTERPRETER = FIXTURES / "python3" / "passthrough_stub.sh"
FAILING_HELPER = FIXTURES / "python3" / "failing_vhost_helper_stub.sh"


class TestPurgeStacksVhosts(unittest.TestCase):
    def _purge(self, apps: str, python3: Path) -> tuple[int, list[list[str]]]:
        with tempfile.TemporaryDirectory() as tmp:
            stub_bin = Path(tmp) / "bin"
            stub_bin.mkdir()
            calls = Path(tmp) / "docker.calls"
            shutil.copy(DOCKER, stub_bin / "docker")
            shutil.copy(python3, stub_bin / "python3")

            env = dict(os.environ)
            env.update(
                STUB_CALLS=str(calls),
                STUB_PYTHON=sys.executable,
                apps=apps,
                SWARM_NAME=SWARM_NAME,
                INFINITO_DOMAIN=default_domain_primary(),
                PATH=f"{stub_bin}:{env['PATH']}",
                BASH_ENV="",
            )
            env.pop("DOMAIN", None)
            proc = subprocess.run(
                ["bash", str(PURGE)],
                cwd=PROJECT_ROOT,
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            lines = (
                calls.read_text().splitlines()  # nocheck: cache-read tempdir log the docker stub appends to in this test
                if calls.exists()
                else []
            )
            return proc.returncode, [line.split("\x1f")[:-1] for line in lines]

    @staticmethod
    def _removals(calls: list[list[str]]) -> list[list[str]]:
        return [call for call in calls if call[2:5] == ["rm", "-f", "--"]]

    def test_the_vhosts_of_a_removed_web_stack_are_deleted_on_the_manager(
        self,
    ) -> None:
        rc, calls = self._purge("web-app-docs", INTERPRETER)
        self.assertEqual(rc, 0)
        removals = self._removals(calls)
        self.assertEqual(len(removals), 1)
        self.assertEqual(removals[0][:2], ["exec", f"{SWARM_NAME}-swarm-mgr-01"])
        domain = f"docs.{default_domain_primary()}"
        for protocol in ("http", "https"):
            self.assertIn(str(SERVERS / protocol / f"{domain}.conf"), removals[0])
            self.assertIn(str(SERVERS / protocol / f"www.{domain}.conf"), removals[0])

    def test_the_vhosts_go_after_the_stack_is_removed(self) -> None:
        _, calls = self._purge("web-app-docs", INTERPRETER)
        stack_rm = calls.index(
            ["exec", f"{SWARM_NAME}-swarm-mgr-01", "docker", "stack", "rm", "docs"]
        )
        self.assertLess(stack_rm, calls.index(self._removals(calls)[0]))

    def test_a_stack_without_a_domain_removes_no_vhost(self) -> None:
        rc, calls = self._purge("svc-dcs-etcd", INTERPRETER)
        self.assertEqual(rc, 0)
        self.assertEqual(self._removals(calls), [])

    def test_a_failing_helper_stops_the_purge(self) -> None:
        rc, calls = self._purge("web-app-docs", FAILING_HELPER)
        self.assertNotEqual(rc, 0)
        self.assertEqual(self._removals(calls), [])


if __name__ == "__main__":
    unittest.main()
