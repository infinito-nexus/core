# covers: roles/svc-runner/meta/services.yml scripts/meta/env/load.sh
from __future__ import annotations

import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.runner.role import project_prefix

LOADER_DIR = Path(PROJECT_ROOT) / "scripts" / "meta" / "env"


class TestPoolJob(unittest.TestCase):
    def test_the_refused_prefix_is_the_one_svc_runner_names_its_stacks_with(
        self,
    ) -> None:
        loader = read_text(str(LOADER_DIR / "load.sh"))
        self.assertIn(f"=~ ^{project_prefix()}-[1-9][0-9]*$ ]]", loader)


if __name__ == "__main__":
    unittest.main()
