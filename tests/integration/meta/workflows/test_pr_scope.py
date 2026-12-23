import shutil
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

from . import PROJECT_ROOT
from ._fake_gh import run_with_fake_gh

SCRIPT_PATH = PROJECT_ROOT / "scripts" / "meta" / "resolve" / "pr" / "scope.sh"
PULL_FILES_GH_BODY = """\

printf '%s\\n' "${GH_FAKE_PULL_FILES_JSON:-}"
"""


@unittest.skipUnless(
    shutil.which("jq"), "jq is required for the shell script under test"
)
class TestPullRequestScope(unittest.TestCase):
    def _run_script(self, *, files_json: str):
        with tempfile.TemporaryDirectory() as temp_dir_str:
            temp_dir = Path(temp_dir_str)
            output_file = temp_dir / "output.txt"

            result = run_with_fake_gh(
                temp_dir,
                SCRIPT_PATH,
                PULL_FILES_GH_BODY,
                {
                    "PR_NUMBER": "42",
                    "GITHUB_OUTPUT": str(output_file),
                    "GH_FAKE_PULL_FILES_JSON": files_json,
                },
                check=True,
            )

            outputs = {}
            for line in read_text(str(output_file)).splitlines():
                if "=" not in line:
                    continue
                key, value = line.split("=", 1)
                outputs[key] = value

            return result, outputs

    def test_agents_only_scope_skips_ci_orchestrator(self):
        files_json = """\
[
  {"filename":"AGENTS.md"},
  {"filename":"agents/skills/i8-debug-local/SKILL.md"},
  {"filename":"agents/routines/develop.py"}
]
"""
        _, outputs = self._run_script(files_json=files_json)
        self.assertEqual(outputs["scope"], "agents")
        self.assertEqual(outputs["run_ci_orchestrator"], "false")

    def test_documentation_only_scope_skips_ci_orchestrator(self):
        files_json = """\
[
  {"filename":"README.md"},
  {"filename":"docs/contributing/flow/pull-request.md"},
  {"filename":".github/PULL_REQUEST_TEMPLATE/documentation.md"},
  {"filename":"docs/contributing/setup.rst"}
]
"""
        _, outputs = self._run_script(files_json=files_json)
        self.assertEqual(outputs["scope"], "documentation")
        self.assertEqual(outputs["run_ci_orchestrator"], "false")

    def test_static_test_change_runs_ci_without_deploy(self):
        files_json = """\
[
  {"filename":"roles/test-e2e-playwright/tests/unit/python/test_spec_secrets_masking.py"},
  {"filename":"tests/lint/README.md"}
]
"""
        _, outputs = self._run_script(files_json=files_json)
        self.assertEqual(outputs["scope"], "full")
        self.assertEqual(outputs["run_ci_orchestrator"], "true")
        self.assertEqual(outputs["deploy"], "false")

    def test_a_role_end_to_end_test_change_keeps_the_deploy(self):
        files_json = """\
[
  {"filename":"roles/web-app-foo/tests/e2e/playwright/playwright.spec.js"}
]
"""
        _, outputs = self._run_script(files_json=files_json)
        self.assertEqual(outputs["deploy"], "true")

    def test_a_role_file_under_a_nested_tests_folder_keeps_the_deploy(self):
        for path in (
            "roles/web-app-foo/templates/tests/unit/app.conf.j2",
            "roles/web-app-foo/files/tests/integration/hook.sh",
            "roles/web-app-foo/tests/e2e/tests/unit/spec.js",
        ):
            with self.subTest(path=path):
                _, outputs = self._run_script(files_json=f'[{{"filename":"{path}"}}]')
                self.assertEqual(outputs["deploy"], "true")

    def test_a_role_change_beside_a_test_change_keeps_the_deploy(self):
        files_json = """\
[
  {"filename":"tests/unit/python/roles/web-app-foo/test_x.py"},
  {"filename":"roles/web-app-foo/tasks/main.yml"}
]
"""
        _, outputs = self._run_script(files_json=files_json)
        self.assertEqual(outputs["deploy"], "true")

    def test_a_test_moved_out_of_a_role_keeps_the_deploy(self):
        files_json = """\
[
  {
    "status": "renamed",
    "filename": "tests/unit/python/roles/web-app-foo/test_x.py",
    "previous_filename": "roles/web-app-foo/files/test_x.py"
  }
]
"""
        _, outputs = self._run_script(files_json=files_json)
        self.assertEqual(outputs["deploy"], "true")

    def test_renamed_agent_file_falls_back_to_full_ci(self):
        files_json = """\
[
  {
    "status": "renamed",
    "filename": "docs/contributing/flow/workflow.md",
    "previous_filename": "AGENTS.md"
  }
]
"""
        _, outputs = self._run_script(files_json=files_json)
        self.assertEqual(outputs["scope"], "full")
        self.assertEqual(outputs["run_ci_orchestrator"], "true")


if __name__ == "__main__":
    unittest.main()
