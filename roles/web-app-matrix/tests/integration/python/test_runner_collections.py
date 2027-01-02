# covers: requirements/requirements.git.yml roles/web-app-matrix/meta/services.yml roles/web-app-matrix/tasks/flavor/ansible/05_run_playbook.yml
"""The runner image loads exactly the collections the role names, as the repository pins them."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-matrix"
PINS = PROJECT_ROOT / "requirements" / "requirements.git.yml"


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRunnerCollections(unittest.TestCase):
    def setUp(self) -> None:
        runner = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["matrix"]["runner"]
        self.names = runner["collections"]

    def staged(self) -> list[dict]:
        """
        Returns:
            The collections the task of the role writes into the build context.
        """
        (task,) = [
            task
            for task in load_yaml_any(
                str(ROLE / "tasks/flavor/ansible/05_run_playbook.yml")
            )
            if "collections.yml" in str(task.get("stack_host_copy"))
        ]
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            (base / PINS.parent.name).symlink_to(PINS.parent)
            result = play_with_fake_container(
                base,
                Path("/bin/true"),
                [{key: task[key] for key in ("name", "stack_host_copy")}],
                {
                    "MATRIX_MDAD_RUNNER_BUILD_DIR": scratch,
                    "MATRIX_MDAD_RUNNER_COLLECTIONS": self.names,
                    "STACK_HOST": "localhost",
                    "IS_STACK_HOST": True,
                },
            )
            self.assertEqual(0, result["rc"], result["output"][-1500:])
            return load_yaml_any(str(base / "collections.yml"))["collections"]

    def test_every_named_collection_arrives_with_its_pin_and_no_other(self) -> None:
        pinned = load_yaml_any(str(PINS))["collections"]
        staged = self.staged()
        self.assertCountEqual(self.names, [entry["name"] for entry in staged])
        for entry in staged:
            self.assertIn(entry, pinned)


if __name__ == "__main__":
    unittest.main()
