# covers: roles/web-app-decidim/files/Dockerfile
from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

DOCKERFILE = PROJECT_ROOT / "roles/web-app-decidim/files/Dockerfile"
KEY = "/code/config/master.key"


class TestImageKeyFile(unittest.TestCase):
    def test_the_build_lets_every_user_read_the_key_file(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            key = Path(folder, KEY.lstrip("/"))
            key.parent.mkdir(parents=True)
            key.write_text("a-key")
            key.chmod(0o600)
            for line in read_text(str(DOCKERFILE)).splitlines():
                if line.startswith("RUN ") and KEY in line:
                    step = line.removeprefix("RUN ").replace(KEY, str(key))
                    subprocess.run(["sh", "-c", step], check=True)
            self.assertEqual(key.stat().st_mode & 0o777, 0o644)


if __name__ == "__main__":
    unittest.main()
