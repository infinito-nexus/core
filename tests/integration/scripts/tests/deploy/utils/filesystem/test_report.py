# covers: scripts/tests/deploy/utils/filesystem/report.sh
"""The summary of a deploy job says which filesystem the job really used."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

REPORT = PROJECT_ROOT / "scripts/tests/deploy/utils/filesystem/report.sh"
APPLIED = """\
m1 docker-dataroot: status=applied requested=btrfs effective=btrfs
m2 docker-dataroot: status=applied-pending-docker requested=btrfs effective=btrfs
m3 docker-dataroot: status=already-prepared requested=btrfs effective=btrfs
"""
DECLINED = """\
m1 docker-dataroot: status=declined requested=zfs effective=overlay reason=no room
"""
HEAD = """\
#### Docker data root, as actually used

| Nodes | Effective | Requested | Status |
|---:|---|---|---|
"""


class TestReport(unittest.TestCase):
    def report(self, mode: str, log: str) -> str:
        with tempfile.TemporaryDirectory() as folder:
            source, summary = Path(folder, "log"), Path(folder, "summary")
            source.write_text(log)
            summary.touch()
            subprocess.run(
                [str(REPORT), str(source)],
                check=True,
                env={
                    "PATH": os.environ["PATH"],
                    "INFINITO_DEPLOY_MODE": mode,
                    "GITHUB_STEP_SUMMARY": str(summary),
                },
            )
            return read_text(str(summary))

    def test_a_swarm_job_shows_what_each_node_did(self) -> None:
        self.assertEqual(
            f"{HEAD}"
            "| 1 | `btrfs` | `btrfs` | applied-pending-docker |\n"
            "| 1 | `btrfs` | `btrfs` | applied |\n"
            "| 1 | `btrfs` | `btrfs` | already-prepared |\n\n",
            self.report("swarm", APPLIED),
        )

    def test_a_kubernetes_job_says_that_no_pod_was_reached(self) -> None:
        self.assertEqual(
            f"{HEAD}"
            "| 3 | `btrfs` | `btrfs` | not reached |\n\n"
            "> [!WARNING]\n"
            "> The data of the pods does not lie on `btrfs`; "
            "this job exercised none of it.\n\n",
            self.report("kubernetes", APPLIED),
        )

    def test_a_refused_filesystem_keeps_its_reason_in_every_mode(self) -> None:
        for mode, warning in (
            ("swarm", "No node applied `zfs`; this job exercised none of it."),
            (
                "kubernetes",
                (
                    "The data of the pods does not lie on `zfs`; "
                    "this job exercised none of it."
                ),
            ),
        ):
            with self.subTest(mode):
                self.assertEqual(
                    f"{HEAD}"
                    "| 1 | `overlay` | `zfs` | declined |\n\n"
                    f"> [!WARNING]\n> {warning}\n\n"
                    "- no room\n\n",
                    self.report(mode, DECLINED),
                )

    def test_a_node_that_was_asked_for_nothing_warns_of_nothing(self) -> None:
        log = "m1: status=unchanged requested=none effective=overlay\n"
        for mode in ("swarm", "kubernetes"):
            with self.subTest(mode):
                self.assertNotIn("WARNING", self.report(mode, log))

    def test_a_job_that_names_no_mode_stops(self) -> None:
        done = subprocess.run(
            [str(REPORT), os.devnull],
            check=False,
            capture_output=True,
            text=True,
            env={"PATH": os.environ["PATH"], "GITHUB_STEP_SUMMARY": os.devnull},
        )
        self.assertNotEqual(0, done.returncode)
        self.assertIn("INFINITO_DEPLOY_MODE is required", done.stderr)


if __name__ == "__main__":
    unittest.main()
