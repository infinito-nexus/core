# covers: roles/web-app-wazuh/tasks/01_securityadmin.yml roles/web-app-wazuh/vars/main.yml roles/web-app-wazuh/meta/services.yml
from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from tests.utils.local_play import run_plays, write_inventory
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE, HOST = "web-app-wazuh", "node-1"
SERVICES = load_yaml_any(str(PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES))
STARTING = "1 ERR: cannot connect to the indexer"
HALF = "0 WARNING: the security index is not there yet"
DONE = "0 Done with success"


class TestTheAuthenticationConfigOfALateIndexer(unittest.TestCase):
    def _load(self, *answers: str) -> tuple[bool, str]:
        """
        Args:
            answers: what securityadmin.sh ends with, call by call; the last
                answer stays.

        Returns:
            Whether the task is green, and all the play printed.
        """
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name in ("group_vars", "roles"):
                (work / name).symlink_to(PROJECT_ROOT / name)
            (work / "bin").mkdir()
            (work / "bin/container").symlink_to(
                Path(__file__).parent / "fixtures/securityadmin.sh"
            )
            (work / "answers").write_text("".join(f"{answer}\n" for answer in answers))
            write_inventory(work, {ROLE: [HOST]}, {HOST: {}})
            step = {"name": ROLE, "tasks_from": "01_securityadmin.yml"}
            play = {
                "hosts": HOST,
                "gather_facts": False,
                "roles": [{"role": ROLE, "when": False}],
                "tasks": [{"ansible.builtin.include_role": step}],
            }
            return run_plays(
                work,
                [play],
                {
                    "WAZUH_INDEXER_CONTAINER_ADDRESS": "indexer-address",
                    "WAZUH_INDEXER_WAIT": {**SERVICES["indexer"]["wait"], "delay": 0},
                },
                FAKE_ANSWERS=str(work / "answers"),
                PATH=f"{work / 'bin'}:{os.environ['PATH']}",
            )

    def test_an_indexer_that_starts_for_minutes_is_waited_for(self) -> None:
        green, output = self._load(*[STARTING] * 20, DONE)
        self.assertTrue(green, output)

    def test_an_answer_without_success_is_asked_for_again(self) -> None:
        green, output = self._load(HALF, DONE)
        self.assertTrue(green, output)

    def test_an_indexer_that_never_takes_the_config_stops_the_deploy(self) -> None:
        for answer in (STARTING, HALF):
            with self.subTest(answer=answer):
                green, output = self._load(answer)
                self.assertFalse(green, output)


if __name__ == "__main__":
    unittest.main()
