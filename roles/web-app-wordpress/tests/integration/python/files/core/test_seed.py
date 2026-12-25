from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-wordpress/files/shell/core/seed.sh"
CHOWN = Path(__file__).parent / "fixtures" / "chown.sh"


class TestSeed(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.image = root / "image"
        self.volume = root / "volume"
        for folder in (self.image / "wp-includes", self.volume, root / "bin"):
            folder.mkdir(parents=True)
        (self.image / ".htaccess").write_text("image")
        (self.image / "wp-includes/version.php").write_text("7.2.1")
        (root / "bin/chown").symlink_to(CHOWN)
        self.log = root / "log"
        self.log.touch()
        self.env = {
            "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
        }

    def seed(self, image: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", "-s", "--", str(image), str(self.volume), "www-data"],
            input=read_text(str(SCRIPT)),
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def volume_files(self) -> dict[str, str]:
        return {
            str(
                path.relative_to(self.volume)
            ): path.read_text()  # nocheck: cache-read tempdir
            for path in self.volume.rglob("*")  # nocheck: project-walk tempdir
            if path.is_file()
        }

    def test_an_upload_from_before_the_seed_stays_beside_the_whole_core(self) -> None:
        upload = self.volume / "wp-content/uploads/photo.jpg"
        upload.parent.mkdir(parents=True)
        upload.write_text("photo")
        done = self.seed(self.image)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            self.volume_files(),
            {
                ".htaccess": "image",
                "wp-includes/version.php": "7.2.1",
                "wp-content/uploads/photo.jpg": "photo",
            },
        )

    def test_the_web_user_owns_the_whole_volume_afterwards(self) -> None:
        self.seed(self.image)
        self.assertEqual(
            self.log.read_text(),  # nocheck: cache-read tempdir
            f"-R www-data:www-data {self.volume}\n",
        )

    def test_a_core_that_could_not_be_copied_fails_the_deploy(self) -> None:
        done = self.seed(self.image.with_name("absent"))
        self.assertNotEqual(done.returncode, 0, "the deploy went on without a core")


if __name__ == "__main__":
    unittest.main()
