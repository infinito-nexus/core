import importlib
import sys
import unittest

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles" / "sys-ctl-hlth-git-settings"
sys.path.insert(0, str(ROLE_DIR / "files" / "python"))
git_core = importlib.import_module("git.core")

EXPECTED = load_yaml_any(str(ROLE_DIR / "files" / "expected.yml"))
LOCAL_REPOSITORY = "core"
WORKFLOW_DIR = PROJECT_ROOT / ".github" / "workflows"


class TestExpectedWorkflows(unittest.TestCase):
    def setUp(self):
        self.listed = EXPECTED["repositories"][LOCAL_REPOSITORY]["pull_request_target"]

    def test_every_listed_workflow_exists_and_runs_on_pull_request_target(self):
        for path in self.listed:
            with self.subTest(path=path):
                workflow = PROJECT_ROOT / path
                self.assertTrue(workflow.is_file(), f"{path} is listed but absent")
                self.assertTrue(
                    git_core.uses_pull_request_target(read_text(str(workflow))),
                    f"{path} is listed but does not run on pull_request_target",
                )

    def test_every_pull_request_target_workflow_is_listed(self):
        found = sorted(
            str(path.relative_to(PROJECT_ROOT))
            for path in WORKFLOW_DIR.iterdir()
            if path.suffix in (".yml", ".yaml")
            and git_core.uses_pull_request_target(read_text(str(path)))
        )
        self.assertEqual(
            found,
            sorted(self.listed),
            "the hourly check reports every unlisted pull_request_target workflow "
            "as rule 100162, so expected.yml must list exactly these",
        )


if __name__ == "__main__":
    unittest.main()
