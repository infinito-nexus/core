"""Contract of the swarm stack-diagnostics collector's output routing.

``scripts/tests/deploy/swarm/utils/collect/diagnostics.sh`` switches its stdout
per section with ``exec``, so a mistake there does not fail a job: it silently
sends a section into the wrong file, or loses the whole capture while the caller
swallows the error with ``|| true``. Pinned here: every section lands in its own
file, no section bleeds into another, the job log gets one line instead of the
whole dump, and an unwritable output directory degrades to stdout rather than
killing the collector.
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

COLLECTOR = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "utils"
    / "collect"
    / "diagnostics.sh"
)
APP_ID = "web-app-gitea"
TOPICS = (
    "compose-tree",
    "images",
    "env-lengths",
    "nfs-exports",
    "nfs-boundary",
    "ganesha-threads",
    "controller-nfs",
    "volumes-mounts",
    "node-resolver",
    "node-disk",
)
MANAGERS = ("lab-mgr-1", "lab-mgr-2", "lab-mgr-3")
WORKERS = ("lab-wrk-1",)
RESOLVER_HEADING = "per-node name resolution state"
CONTROLLER_ADDRESS = "198.51.100.1"
IP_STUB = f"""#!{sys.executable}
import ipaddress
import sys

args = sys.argv[1:]
wanted = args[args.index("to") + 1] if "to" in args else "0.0.0.0/0"
if ipaddress.ip_address("{CONTROLLER_ADDRESS}") in ipaddress.ip_network(wanted):
    print("    inet {CONTROLLER_ADDRESS}/24 scope global lab")
"""


class TestSwarmDiagnosticsRouting(unittest.TestCase):
    def _run(
        self, tmp: Path, rescue: Path, **overrides: str
    ) -> subprocess.CompletedProcess:
        stub_bin = tmp / "bin"
        stub_bin.mkdir()
        docker = stub_bin / "docker"
        docker.write_text("#!/usr/bin/env bash\necho stub-docker-output\nexit 0\n")
        docker.chmod(0o755)
        ip = stub_bin / "ip"
        ip.write_text(IP_STUB)
        ip.chmod(0o755)

        env = dict(os.environ)
        env.update(
            APP_ID=APP_ID,
            INFINITO_RESCUE_DIAGNOSTICS_DIR=str(rescue),
            INFINITO_SWARM_NFS_EXPORT_BASE="/srv/nfs",
            INFINITO_SWARM_NFS_STATE_PATH="/srv/nfs/state",
            SWARM_LAB_MANAGERS=" ".join(MANAGERS),
            SWARM_LAB_WORKERS=" ".join(WORKERS),
            PATH=f"{stub_bin}:{env['PATH']}",
            BASH_ENV="",
        )
        env.update(overrides)
        return subprocess.run(
            ["bash", str(COLLECTOR)],
            cwd=PROJECT_ROOT,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    def test_every_section_lands_in_its_own_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rescue = Path(tmp) / "rescue"
            self._run(Path(tmp), rescue)
            out = rescue / f"{APP_ID}-stack"
            for topic in TOPICS:
                self.assertTrue(
                    (out / f"{topic}.txt").is_file(), f"{topic}.txt was not written"
                )

    def test_a_section_does_not_bleed_into_another_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rescue = Path(tmp) / "rescue"
            self._run(Path(tmp), rescue)
            out = rescue / f"{APP_ID}-stack"
            carrying = [
                path.name
                for path in sorted(out.glob("*.txt"))
                if RESOLVER_HEADING in read_text(str(path))
            ]
            self.assertEqual(carrying, ["node-resolver.txt"])

    def test_every_manager_and_worker_of_the_lab_is_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rescue = Path(tmp) / "rescue"
            self._run(Path(tmp), rescue)
            section = read_text(str(rescue / f"{APP_ID}-stack" / "node-disk.txt"))
        for node in (*MANAGERS, *WORKERS):
            self.assertIn(f"=== {node} ===", section)

    def test_the_job_log_gets_one_line_not_the_dump(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            rescue = Path(tmp) / "rescue"
            proc = self._run(Path(tmp), rescue)
            self.assertEqual(len(proc.stdout.strip().splitlines()), 1)
            self.assertIn(str(rescue), proc.stdout)
            self.assertNotIn(RESOLVER_HEADING, proc.stdout)

    def test_an_unwritable_output_dir_degrades_to_stdout(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "blocker"
            blocker.write_text("not a directory\n")
            proc = self._run(Path(tmp), blocker / "rescue")
            self.assertIn("no writable output dir", proc.stdout)
            self.assertIn(RESOLVER_HEADING, proc.stdout)

    def _controller_section(self, lab_subnet: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            rescue = Path(tmp) / "rescue"
            self._run(Path(tmp), rescue, INFINITO_SWARM_LAB_SUBNET=lab_subnet)
            return read_text(str(rescue / f"{APP_ID}-stack" / "controller-nfs.txt"))

    def test_a_controller_address_in_the_configured_range_is_shown(self) -> None:
        section = self._controller_section("198.51.100.0/24")
        self.assertIn(f"inet {CONTROLLER_ADDRESS}/24", section)
        self.assertNotIn("controller has no", section)

    def test_a_range_without_a_controller_address_is_named(self) -> None:
        section = self._controller_section("203.0.113.0/24")
        self.assertIn("(controller has no 203.0.113.0/24 address)", section)
        self.assertNotIn(CONTROLLER_ADDRESS, section)


if __name__ == "__main__":
    unittest.main()
