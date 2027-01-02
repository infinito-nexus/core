# covers: roles/web-app-wazuh/tasks/04_content.yml roles/web-app-wazuh/files/python/content.py roles/web-app-wazuh/files/wazuh/** roles/web-app-wazuh/vars/main.yml roles/web-app-wazuh/meta/services.yml plugins/lookup/wazuh_ruleset.py plugins/lookup/wazuh_messages.py
from __future__ import annotations

import json
import os
import tempfile
import unittest
import urllib.parse
from pathlib import Path

from tests.utils.local_play import run_plays, write_inventory
from tests.utils.wazuh.files import now
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE, HOST = "web-app-wazuh", "node-1"
PROMETHEUS = "web-app-prometheus"
PASSWORD = "Canary-Value-1"
STARTING = [75, "", "the indexer does not answer yet"]
HALF_WAY = "Wazuh uses the new content only in part until a deploy succeeds."
REFUSED = [1, "", f"{HALF_WAY} unknown helper 'strats_with'"]
SCRIPT = PROJECT_ROOT / "roles" / ROLE / "files/python/content.py"
META = PROJECT_ROOT / "roles" / ROLE / ROLE_FILE_META_SERVICES


class TestTheContentOfTheRolesReachesTheManager(unittest.TestCase):
    def load(self, *answers: list, beside: tuple[str, ...] = ()) -> tuple[bool, str]:
        """
        Args:
            answers: exit code, output and complaint of the loader, call by
                call; the last answer stays.
            beside: the other roles on the host.

        Returns:
            Whether the task is green, and all the play printed.
        """
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            for name in ("group_vars", "roles"):
                (work / name).symlink_to(PROJECT_ROOT / name)
            (work / "bin").mkdir()
            (work / "bin/container").symlink_to(
                Path(__file__).parent / "fixtures/_content_container.py"
            )
            (work / "answers").write_text(json.dumps(answers))
            groups = {role: [HOST] for role in (ROLE, *beside)}
            write_inventory(work, groups, {HOST: {}})
            step = {"name": ROLE, "tasks_from": "04_content.yml"}
            play = {
                "hosts": HOST,
                "gather_facts": False,
                "roles": [{"role": ROLE, "when": False}],
                "tasks": [{"ansible.builtin.include_role": step}],
            }
            result = run_plays(
                work,
                [play],
                {
                    "WAZUH_MANAGER_CONTAINER_ADDRESS": "manager-address",
                    "WAZUH_INDEXER_CONTAINER_ADDRESS": "indexer-address",
                    "WAZUH_INDEXER_WAIT": {"retries": 5, "delay": 0},
                    "WAZUH_INDEXER_ADMIN_PASSWORD": PASSWORD,
                    "MASK_CREDENTIALS_IN_LOGS": True,
                },
                "-vv",
                FAKE_ANSWERS=str(work / "answers"),
                FAKE_GIVEN=str(work / "given"),
                PATH=f"{work / 'bin'}:{os.environ['PATH']}",
            )
            self.given = json.loads(now(work / "given"))
            return result

    def test_the_manager_runs_the_loader_with_what_the_roles_declare(self) -> None:
        green, output = self.load([0, "OK", ""])
        self.assertTrue(green, output)
        self.assertEqual(["exec", "-i", "manager-address"], self.given["command"][:3])
        self.assertEqual(
            read_text(str(SCRIPT)).strip(), self.given["command"][-1].strip()
        )
        given = json.loads(self.given["input"])
        self.assertEqual(PASSWORD, given["password"])
        declared = load_yaml_any(str(META))["manager"]["content"]
        self.assertEqual(
            (declared["minutes"], declared["limits"]["monitors"]),
            (given["minutes"], given["maximum"]),
        )
        titles = [part["metadata"]["title"] for part in given["integrations"]]
        self.assertIn("infinito-applications", titles)
        self.assertNotIn(PASSWORD, output)
        self.assertIn("changed=0", output)

    def test_the_messages_go_to_the_alertmanager_the_indexer_sees(self) -> None:
        seen = [0, "192.0.2.7      STREAM alertmanager", ""]
        green, output = self.load(seen, [0, "OK", ""], beside=(PROMETHEUS,))
        self.assertTrue(green, output)
        (channel,) = json.loads(self.given["input"])["messages"]["channels"].values()
        self.assertEqual(
            "192.0.2.7", urllib.parse.urlsplit(channel["webhook"]["url"]).hostname
        )

    def test_new_content_is_a_change(self) -> None:
        green, output = self.load([0, "CHANGED", ""])
        self.assertTrue(green, output)
        self.assertIn("changed=1", output)

    def test_a_manager_that_still_starts_is_waited_for(self) -> None:
        green, output = self.load(STARTING, STARTING, [0, "OK", ""])
        self.assertTrue(green, output)

    def test_refused_content_stops_the_deploy_and_says_why(self) -> None:
        green, output = self.load(REFUSED)
        self.assertFalse(green, output)
        self.assertIn(f"{HALF_WAY} unknown helper", output)
        self.assertNotIn("is still in use", output)
        self.assertNotIn(PASSWORD, output)


if __name__ == "__main__":
    unittest.main()
