import importlib
import unittest

from utils.cache.yaml import load_yaml_any

_unit = importlib.import_module("roles.test-e2e-playwright.tests.unit.python")
ROLE = _unit.ROLE
role_task = _unit.role_task


class TestParallelOrchestration(unittest.TestCase):
    def test_each_parallel_run_keeps_output_result_and_retry_count_with_its_reports(
        self,
    ):
        keep = role_task("04_collect.yml", "📋")
        tasks = load_yaml_any(
            str(ROLE / "tasks" / "04_collect.yml"), default_if_missing=[]
        )
        holder = next(
            i for i, t in enumerate(tasks) if keep in [t, *t.get("block", [])]
        )
        archive = next(i for i, t in enumerate(tasks) if t["name"].startswith("🗄️"))
        self.assertLess(holder, archive)


if __name__ == "__main__":
    unittest.main()
