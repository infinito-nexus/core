# covers: roles/web-app-navigator/tasks/utils/pod_source.yml roles/web-app-navigator/files/shell/stage_source.sh roles/web-app-navigator/meta/volumes.yml roles/web-app-navigator/vars/main.yml plugins/** utils/** roles/web-app-dashboard/tests/integration/python/tasks/**
from __future__ import annotations

import importlib
import shutil
import tempfile
import unittest
from pathlib import Path

from utils.modes import KUBERNETES
from utils.roles.mapping import ROLE_FILE_META_MAIN, ROLE_FILE_VARS_MAIN

_play = importlib.import_module(
    "roles.web-app-dashboard.tests.integration.python.tasks._play"
)

ROLE = "web-app-navigator"
READ = {
    "roles/web-app-a/README.md",
    f"roles/web-app-a/{ROLE_FILE_META_MAIN}",
    "roles/web-app-b/README.md",
    f"roles/web-app-b/{ROLE_FILE_META_MAIN}",
    "inventories/bundles/servers/office/inventory.yml",
}
UNREAD = {
    f"roles/web-app-a/{ROLE_FILE_VARS_MAIN}",
    "roles/web-app-a/files/docs/README.md",
    "inventories/lab/secret.yml",
}


@unittest.skipUnless(_play.PLAYBOOK.is_file(), f"{_play.PLAYBOOK} is required")
class TestPodSource(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.source = Path(scratch.name, "core")
        self.staged = Path(scratch.name, "services", "source")
        for path in READ | UNREAD:
            file = self.source / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(path)

    def _stage(self) -> object:
        stage = {"name": ROLE, "tasks_from": "utils/pod_source.yml"}
        return _play.outcome(
            ROLE,
            [{"ansible.builtin.include_role": stage}],
            KUBERNETES,
            "infinito-navigator",
            {
                "applications": {ROLE: {}},
                "path_infinito_output": {"stdout": str(self.source)},
                "NAVIGATOR_POD_SOURCE": str(self.staged),
            },
            "navigator_pod_source is changed",
        )

    def _found(self) -> set[str]:
        return {
            str(file.relative_to(self.staged))
            for file in self.staged.rglob(
                "*"
            )  # nocheck: project-walk  the fixture tempdir
            if file.is_file()
        }

    def test_the_folder_follows_what_the_slides_read_and_nothing_else(self) -> None:
        self.assertIs(self._stage(), True)
        self.assertEqual(READ, self._found())
        self.assertIs(self._stage(), False)
        shutil.rmtree(self.source / "roles/web-app-b")
        self.assertIs(self._stage(), True)
        self.assertEqual(
            {path for path in READ if "web-app-b" not in path}, self._found()
        )


if __name__ == "__main__":
    unittest.main()
