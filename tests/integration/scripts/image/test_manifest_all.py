# covers: scripts/image/manifest_all.sh cli/meta/ci/tested_tree/rules.py
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.meta.ci.tested_tree.rules import RefusedError, recorded_images

from ._registry import IMAGES, digest_of, run_image_script

DISTROS = ("arch", "debian")
TAG = "ci-0123"


class TestManifestAll(unittest.TestCase):
    def _log(self, refused: str) -> tuple[int, str]:
        """
        Args:
            refused: text that makes a docker call containing it fail.

        Returns:
            The exit status and the log GitHub keeps of the step.
        """
        with tempfile.TemporaryDirectory() as raw:
            digests = Path(raw) / "digests"
            digests.mkdir()
            for distro in DISTROS:
                for arch in ("amd64", "arm64"):
                    (digests / f"{distro}.{arch}").write_text(f"sha256:{arch}")
            done, _ = run_image_script(
                Path(raw),
                "manifest_all.sh",
                {
                    "IMAGE_TAG": TAG,
                    "IMAGE_ARCHITECTURES": "amd64 arm64",
                    "IMAGE_DIGEST_DIR": str(digests),
                    "INFINITO_DISTROS": " ".join(DISTROS),
                },
                refused=refused,
            )
        lines = done.stdout.splitlines()
        return done.returncode, "\n".join(f"2026-12-20T09:00:00.1Z {x}" for x in lines)

    def test_main_reads_the_digest_behind_every_tag(self) -> None:
        status, log = self._log(refused="")
        self.assertEqual(status, 0)
        self.assertEqual(
            recorded_images(log, DISTROS),
            {distro: digest_of(f"{IMAGES}/{distro}:{TAG}") for distro in DISTROS},
        )

    def test_an_unknown_digest_leaves_the_run_green_and_main_on_its_own(self) -> None:
        status, log = self._log(refused=f"inspect {IMAGES}/debian")
        self.assertEqual(status, 0)
        with self.assertRaises(RefusedError):
            recorded_images(log, DISTROS)

    def test_an_image_without_its_tag_is_not_written_down(self) -> None:
        status, log = self._log(refused=f"--tag {IMAGES}/debian")
        self.assertNotEqual(status, 0)
        self.assertEqual(
            list(recorded_images(log, ("arch",))),
            ["arch"],
        )


if __name__ == "__main__":
    unittest.main()
