# covers: roles/web-svc-cdn/meta/services.yml roles/web-svc-cdn/files/shell/build_assets.sh tests/utils/pod_image.py tests/integration/infrastructure/kubernetes/_start.py roles/web-svc-cdn/tests/integration/python/fixtures/**
from __future__ import annotations

import json
import shutil
import unittest
from pathlib import Path
from typing import ClassVar

from tests.integration.infrastructure.kubernetes._start import StartCase
from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.files import read_text

FIXTURES = Path(__file__).parent / "fixtures"


@unittest.skipUnless(shutil.which("node"), "node is not available in PATH")
class TestStartRights(StartCase, unittest.TestCase):
    role = "web-svc-cdn"
    service = "build"
    command = (str(FIXTURES / "start.sh"),)
    files: ClassVar[dict[str, str]] = {
        "/build_assets.sh": read_text(
            str(PROJECT_ROOT / "roles/web-svc-cdn/files/shell/build_assets.sh")
        ),
        "/pkgsrc/app/package.json": json.dumps({"dependencies": {"demo": "1.0.0"}}),
        "/pkgsrc/app/package-lock.json": "{}",
    }
    tools = FIXTURES / "image"

    @unprivileged
    def test_the_mirror_is_built_with_the_folders_the_pod_gets(self) -> None:
        _, done = self.start()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.endswith("a {}\n"), done.stdout)


if __name__ == "__main__":
    unittest.main()
