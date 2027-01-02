# covers: scripts/image/cleanup.sh
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

GH = Path(__file__).parent / "fixtures" / "gh_packages.sh"
RUNNING = "a" * 40
ENDED = "b" * 40
TAGS = {
    1: [f"ci-{RUNNING}"],
    2: [f"ci-{RUNNING}-amd64"],
    3: [f"ci-{RUNNING}-arm64"],
    4: [f"ci-{ENDED}"],
    5: [f"ci-{ENDED}-arm64"],
    6: ["v1.2.3", f"ci-{ENDED}-amd64"],
}


class TestCleanup(unittest.TestCase):
    def deleted(self) -> set[int]:
        with tempfile.TemporaryDirectory() as raw:
            scratch = Path(raw)
            (scratch / "gh").symlink_to(GH)
            (scratch / "runs.json").write_text(
                json.dumps({"workflow_runs": [{"id": 1, "head_sha": RUNNING}]})
            )
            (scratch / "versions.json").write_text(
                json.dumps(
                    [
                        {
                            "id": number,
                            "created_at": "2026-01-01T00:00:00Z",
                            "metadata": {"container": {"tags": tags}},
                        }
                        for number, tags in TAGS.items()
                    ]
                )
            )
            log = scratch / "deleted"
            log.touch()
            done = subprocess.run(
                ["bash", "scripts/image/cleanup.sh"],
                cwd=PROJECT_ROOT,
                env={
                    **os.environ,
                    "PATH": f"{scratch}{os.pathsep}{os.environ['PATH']}",
                    "DAYS": "7",
                    "OWNER": "example",
                    "REPOSITORY": "example/core",
                    "REPO_PREFIX": "core",
                    "INFINITO_IMAGE_REPOSITORY": "",
                    "INFINITO_DISTROS": "debian",
                    "GH_RUNS": str(scratch / "runs.json"),
                    "GH_VERSIONS": str(scratch / "versions.json"),
                    "GH_DELETED": str(log),
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0, done.stderr)
            return {
                int(line)
                for line in log.read_text().splitlines()  # nocheck: cache-read  tempdir
            }

    def test_every_image_of_a_running_pipeline_stays(self) -> None:
        self.assertEqual(self.deleted(), {4, 5})


if __name__ == "__main__":
    unittest.main()
