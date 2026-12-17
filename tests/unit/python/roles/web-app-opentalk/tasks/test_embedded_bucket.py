# covers: ** reason: observe recorded it reading the repository as a whole
from __future__ import annotations

import unittest
from pathlib import Path

from utils.cache.files import iter_project_files
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles" / "web-app-opentalk" / "tasks"


def task_files() -> list[Path]:
    return sorted(
        Path(path)
        for path in iter_project_files(extensions=(".yml",))
        if Path(path).is_relative_to(TASKS)
    )


class TestEmbeddedBucket(unittest.TestCase):
    def test_role_never_creates_the_bucket_the_sidecar_creates(self) -> None:
        files = task_files()
        self.assertTrue(files)
        for path in files:
            with self.subTest(path=path.name):
                self.assertNotIn("s3.bucket.create", repr(load_yaml_any(path)))


if __name__ == "__main__":
    unittest.main()
