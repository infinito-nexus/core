from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.utils.local_play import PLAYBOOK, run_plays, write_inventory
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

ROLE_DIR = PROJECT_ROOT / "roles/web-app-nodered"


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestStagedEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.pending = self.root / "pending"
        (self.root / "files").symlink_to(ROLE_DIR / "files")
        write_inventory(self.root, {}, {"localhost": {}})

    def _staging(self) -> dict:
        (staging,) = (
            task
            for task in load_yaml_any(ROLE_DIR / "tasks/00_core.yml")
            if "stack_host_copy" in task
        )
        copy = {**staging["stack_host_copy"], "dest": f"{self.stage}/{{{{ item }}}}/"}
        return {**staging, "stack_host_copy": copy}

    def _handlers(self) -> list[dict]:
        mark = {"content": "", "dest": str(self.pending), "mode": "0644"}
        stand_ins = {
            "compose-pending": {"ansible.builtin.copy": mark},
            "compose-build": {"ansible.builtin.assert": {"that": "builds"}},
            "compose-up": {"ansible.builtin.assert": {"that": True}},
        }
        return [
            {"name": f"Stand in for {listen}", "listen": listen, **action}
            for listen, action in stand_ins.items()
        ]

    def deploy(self, builds: bool) -> bool:
        """
        Args:
            builds: whether the image of the engine can be built.

        Returns:
            Whether the deploy came to its end.
        """
        play = {
            "hosts": "localhost",
            "gather_facts": False,
            "tasks": [self._staging()],
            "handlers": self._handlers(),
        }
        variables = {
            "IS_STACK_HOST": True,
            "application_id": "web-app-nodered",
            "builds": builds,
        }
        ended, _ = run_plays(self.root, [play], variables)
        return ended

    def test_a_failed_build_leaves_the_mark_that_repeats_it(self) -> None:
        self.assertFalse(self.deploy(builds=False))
        self.assertTrue((self.stage / "javascript/deploy.js").is_file())
        self.assertTrue(self.pending.is_file())

    def test_the_next_deploy_stages_nothing_new_so_only_the_mark_tells(self) -> None:
        self.assertFalse(self.deploy(builds=False))
        self.pending.unlink(missing_ok=True)
        self.assertTrue(self.deploy(builds=False))
        self.assertFalse(self.pending.exists())


if __name__ == "__main__":
    unittest.main()
