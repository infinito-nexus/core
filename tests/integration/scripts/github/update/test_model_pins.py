from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str

WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "cron-update.yml"


def _steps() -> list[dict]:
    jobs = load_yaml_str(read_text(str(WORKFLOW)))["jobs"]
    return jobs["update-model-pins"]["steps"]


class TestModelPinsJob(unittest.TestCase):
    def test_every_run_is_one_line_calling_an_existing_script(self) -> None:
        for step in _steps():
            run = step.get("run")
            if run is None:
                continue
            with self.subTest(step=step["name"]):
                self.assertNotIn("\n", run.strip())
                self.assertTrue((PROJECT_ROOT / run.split()[1]).is_file())


if __name__ == "__main__":
    unittest.main()
