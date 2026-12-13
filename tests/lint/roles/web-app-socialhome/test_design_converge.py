from __future__ import annotations

import importlib
import json
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-socialhome.test_design_converge"
)
HELPER = _unit.HELPER
_tasks = _unit._tasks
URL = "SOCIALHOME_INTERNAL_URL"
CREDENTIALS = (
    "SOCIALHOME_ADMIN_PASSWORD",
    "socialhome_theme_headers",
    "socialhome_theme_token.content",
)
CARRIER_PARAMS = ("netns_request_body", "netns_request_headers")


class TestTheApiIsReachedInsideTheContainerNamespace(unittest.TestCase):
    def test_every_call_runs_through_the_netns_request_helper(self) -> None:
        calls = [task for task in _tasks() if URL in json.dumps(task, default=str)]
        for task in calls:
            with self.subTest(task=task["name"]):
                self.assertNotIn("uri_retry", task)
                self.assertNotIn("ansible.builtin.uri", task)
                self.assertNotIn("when", task)
                self.assertIn(HELPER, task["ansible.builtin.include_tasks"])

    def test_the_credentials_ride_only_in_the_masked_request(self) -> None:
        carriers = [
            task
            for task in _tasks()
            if "ansible.builtin.set_fact" not in task
            and any(marker in json.dumps(task, default=str) for marker in CREDENTIALS)
        ]
        for task in carriers:
            with self.subTest(task=task["name"]):
                rest = {
                    **task,
                    "vars": {
                        key: value
                        for key, value in task["vars"].items()
                        if key not in CARRIER_PARAMS
                    },
                }
                for marker in CREDENTIALS:
                    self.assertNotIn(marker, json.dumps(rest, default=str))


if __name__ == "__main__":
    unittest.main()
