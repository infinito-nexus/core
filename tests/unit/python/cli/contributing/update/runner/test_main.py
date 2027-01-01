# covers: cli/contributing/update/runner/__main__.py utils/github/variant/pools.py utils/update/runner.py
from __future__ import annotations

import io
import runpy
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

import cli.contributing.update.runner.__main__ as runner_main
from utils.cache.files import PROJECT_ROOT, read_text
from utils.github.variant.pools import ARCHITECTURES, RUNNERS

HEAD = "| Image | Architecture | YAML Label | Included Software |"
X64 = "| Ubuntu 98.04 | x64 | `ubuntu-latest` or `ubuntu-98.04` | x |"
ARM64 = "| Ubuntu 98.10 Arm64 | arm64 | `ubuntu-98.10-arm` | x |"
WORKFLOW_FILE = ".github/workflows/call-test.yml"
WORKFLOW = "jobs:\n  build:\n    runs-on: ubuntu-%s\n"


class TestMain(unittest.TestCase):
    def _run(self, *rows: str, workflow: str) -> tuple[int, str, str, dict]:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / WORKFLOW_FILE
            table = root / runner_main.RUNNER_TABLE
            for path in (target, table):
                path.parent.mkdir(parents=True)
            target.write_text(workflow, encoding="utf-8")
            shutil.copy(PROJECT_ROOT / runner_main.RUNNER_TABLE, table)
            said = io.StringIO()
            with (
                patch.object(
                    runner_main, "document", return_value="\n".join((HEAD, *rows))
                ),
                patch("sys.argv", ["runner", "--repo-root", tmp]),
                redirect_stdout(said),
            ):
                code = runner_main.main()
            runners = runpy.run_path(str(table))["RUNNERS"]
            return code, said.getvalue(), read_text(str(target)), runners

    def test_the_workflows_and_the_deploy_matrix_follow_both_architectures(
        self,
    ) -> None:
        code, said, workflow, runners = self._run(
            X64, ARM64, workflow=WORKFLOW % "24.04-arm"
        )
        self.assertEqual(code, 0)
        self.assertEqual(workflow, WORKFLOW % "98.10-arm")
        self.assertEqual(
            runners, {"amd64": "ubuntu-98.04", "arm64": "ubuntu-98.10-arm"}
        )
        self.assertEqual(tuple(runners), ARCHITECTURES)
        self.assertIn(f"- {WORKFLOW_FILE}\n", said)
        self.assertIn(f"- {runner_main.RUNNER_TABLE}\n", said)

    def test_a_table_without_one_architecture_changes_nothing(self) -> None:
        old = WORKFLOW % "24.04"
        code, said, workflow, runners = self._run(X64, workflow=old)
        self.assertEqual((code, workflow, runners), (1, old, RUNNERS))
        self.assertIn("arm64", said)


if __name__ == "__main__":
    unittest.main()
