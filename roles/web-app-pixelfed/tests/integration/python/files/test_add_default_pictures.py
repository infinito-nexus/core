from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-pixelfed/files/shell/add_default_pictures.sh"
FAKE_CONTAINER = Path(__file__).parent / "fixtures" / "container.sh"
PICTURES = ("no-preview.png", "avatars/default.jpg", "headers/default.jpg")


class TestAddDefaultPictures(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.stage = self.root / "stage"
        self.public = self.root / "public"
        self.public.mkdir()
        (self.root / "container").symlink_to(FAKE_CONTAINER)
        for name in PICTURES:
            (self.stage / name).parent.mkdir(parents=True, exist_ok=True)
            (self.stage / name).write_text(f"default {name}", encoding="utf-8")

    def _add(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(SCRIPT), self.stage, "cid", "33", self.public, *PICTURES],
            capture_output=True,
            check=False,
            env={**os.environ, "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}"},
            text=True,
            timeout=30,
        )

    def _public(self) -> dict[str, str]:
        return {
            name: (self.public / name).read_text()  # nocheck: cache-read tempdir
            for name in PICTURES
        }

    def test_an_empty_storage_receives_every_picture(self) -> None:
        completed = self._add()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(self._public(), {name: f"default {name}" for name in PICTURES})

    def test_a_picture_the_storage_holds_stays_as_it_is(self) -> None:
        own = self.public / "headers/default.jpg"
        own.parent.mkdir()
        own.write_text("own banner", encoding="utf-8")
        completed = self._add()
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertEqual(
            self._public(),
            {name: f"default {name}" for name in PICTURES}
            | {"headers/default.jpg": "own banner"},
        )

    def test_a_picture_missing_from_the_stage_fails_the_deploy(self) -> None:
        (self.stage / "no-preview.png").unlink()
        self.assertNotEqual(self._add().returncode, 0)


if __name__ == "__main__":
    unittest.main()
