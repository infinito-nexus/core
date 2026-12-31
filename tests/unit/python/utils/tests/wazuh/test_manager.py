# covers: utils/tests/wazuh/manager.py
from __future__ import annotations

import time
import unittest
import unittest.mock
import urllib.parse

from utils.tests.wazuh import manager
from utils.tests.wazuh.manager import LOADER, PAUSE, Manager

GIT, VISITOR = "web-app-gitea", "192.0.2.1"
AUTHOR = "Acme"
SETTINGS = {
    "url": "http://127.0.0.1:9200",
    "username": "",
    "password": "",
    "ca": None,
    "timeout": 1,
    "author": AUTHOR,
    "root": "decoder/acme/0",
    "minutes": 1,
    "maximum": 3,
    "integrations": [],
    "messages": {"channels": {}, "denied": None, "findings": None, "counted": {}},
}


class ManagerCase(unittest.TestCase):
    def setUp(self) -> None:
        self.waited: list[float] = []
        self.manager = Manager(SETTINGS, PAUSE * 3, self.waited.append)


class TestAnIndexerThatStarts(ManagerCase):
    def test_a_step_is_repeated_until_the_indexer_is_ready(self) -> None:
        step = unittest.mock.Mock(side_effect=[LOADER.NotReadyError("early"), "done"])
        self.assertEqual("done", self.manager.patiently(step))
        self.assertEqual([PAUSE], self.waited)

    def test_it_ends_with_the_reason_when_the_time_is_over(self) -> None:
        step = unittest.mock.Mock(side_effect=LOADER.NotReadyError("no policy yet"))
        with self.assertRaisesRegex(SystemExit, "no policy yet"):
            self.manager.patiently(step)
        self.assertEqual(PAUSE * 3, sum(self.waited))


class TestTheContentOfAllRoles(ManagerCase):
    def test_content_of_somebody_else_stops_it_before_anything_is_written(self) -> None:
        self.manager.content = unittest.mock.Mock()
        self.manager.content.refuse_foreign.side_effect = SystemExit("rename it")
        with (
            unittest.mock.patch.object(LOADER, "publish") as written,
            self.assertRaisesRegex(SystemExit, "rename it"),
        ):
            self.manager.publish()
        written.assert_not_called()

    def test_it_gives_the_loader_the_content_of_every_role(self) -> None:
        settings = manager.settings_of("http://127.0.0.1:9200")
        rules = [one for held in settings["integrations"] for one in held["rules"]]
        files = list(manager.ROLES_DIR.glob("*/files/wazuh/rules/**/*.yml"))
        self.assertGreater(len(files), 0)
        self.assertEqual(len(files), len(rules))
        self.assertTrue(all(one["samples"] for one in settings["integrations"]))


class TestTheAlertsOfTheMonitors(ManagerCase):
    def answer(self, method: str, path: str, body: dict | None = None) -> dict:
        if path.endswith("/_search"):
            ours = {"name": f"{AUTHOR}: guessing", "owner": LOADER.COUNTED}
            other = {"name": "somebody else", "owner": LOADER.COUNTED}
            hits = [{"_id": "1", "_source": ours}, {"_id": "2", "_source": other}]
            return {"hits": {"hits": hits}}
        self.executed.append(path)
        key = {LOADER.key_of(manager.APPLICATION): GIT, "source_address": VISITOR}
        alert = {"agg_alert_content": {"bucket": {"key": key}}}
        return {"trigger_results": {"one": {"agg_result_buckets": {"a": alert}}}}

    def test_only_ours_are_asked_about_the_lines_just_stored(self) -> None:
        self.executed: list[str] = []
        with unittest.mock.patch.object(self.manager.indexer, "call", self.answer):
            found = self.manager.alerts()
        self.assertEqual({(GIT, VISITOR): {f"{AUTHOR}: guessing"}}, found)
        (path,) = self.executed
        asked = urllib.parse.parse_qs(urllib.parse.urlsplit(path).query)
        self.assertIn("/1/", path)
        self.assertEqual(["true"], asked["dryrun"])
        end = int(asked["period_end"][0].removesuffix("ms")) / 1000
        self.assertGreater(end - self.manager.detection.minutes * 60, time.time())


if __name__ == "__main__":
    unittest.main()
