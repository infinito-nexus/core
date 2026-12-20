# covers: roles/web-app-socialhome/** roles/web-app-socialhome/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/sys-svc-compose/tasks/utils/netns_request.yml
from __future__ import annotations

import json
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.templating.ansible import _trust_as_template

ROLE = PROJECT_ROOT / "roles" / "web-app-socialhome"
CONVERGE = ROLE / "tasks" / "02_design" / "converge.yml"
HELPER = "roles/sys-svc-compose/tasks/utils/netns_request.yml"


def _tasks() -> list[dict]:
    return DataLoader().load_from_file(str(CONVERGE), trusted_as_template=True)


def _task(fragment: str) -> dict:
    return next(task for task in _tasks() if fragment in task["name"])


def _answer(status: int, content: dict) -> dict:
    return {"rc": 0, "status": status, "content": json.dumps(content)}


def _templated(node, **variables):
    return Templar(loader=DataLoader(), variables=variables).template(node)


class TestTheAnswersAreRead(unittest.TestCase):
    def test_the_token_becomes_the_bearer_header(self) -> None:
        headers = _task("Keep the administrator headers")["ansible.builtin.set_fact"]
        self.assertEqual(
            {"Authorization": "Bearer t0k"},
            _templated(
                headers["socialhome_theme_headers"],
                socialhome_theme_token=_answer(200, {"token": "t0k"}),
            ),
        )

    def test_the_primary_colour_is_held_in_lower_case(self) -> None:
        fact = _task("Hold the household primary colour")["ansible.builtin.set_fact"]
        self.assertEqual(
            "#a1b2c3",
            _templated(
                fact["socialhome_theme_primary_current"],
                socialhome_theme_answer=_answer(200, {"primary_color": "#A1B2C3"}),
            ),
        )

    def test_the_household_name_is_held(self) -> None:
        fact = _task("Hold the household name")["ansible.builtin.set_fact"]
        self.assertEqual(
            "Home",
            _templated(
                fact["socialhome_name_current"],
                socialhome_instance_config=_answer(200, {"instance_name": "Home"}),
            ),
        )

    def test_a_write_fails_on_any_status_but_200(self) -> None:
        command = next(
            task
            for task in DataLoader().load_from_file(
                str(PROJECT_ROOT / HELPER), trusted_as_template=True
            )
            if "ansible.builtin.command" in task
        )
        for fragment in ("Write the household primary colour", "Rename the household"):
            params = _task(fragment)["vars"]
            for status, failed in ((200, False), (403, True)):
                with self.subTest(task=fragment, status=status):
                    self.assertIs(
                        failed,
                        _templated(
                            _trust_as_template(
                                "{{ (" + command["failed_when"] + ") | bool }}"
                            ),
                            netns_request_status=params["netns_request_status"],
                            netns_request_answer={
                                "rc": 0,
                                "stdout": json.dumps(
                                    {"status": status, "content": "{}"}
                                ),
                            },
                        ),
                    )

    def test_the_rename_is_skipped_without_a_target(self) -> None:
        skip = _task("Rename the household")["vars"]["netns_request_skip"]
        for target, skipped in (("", True), ("Home", False)):
            with self.subTest(target=target):
                self.assertIs(skipped, _templated(skip, socialhome_name_target=target))


if __name__ == "__main__":
    unittest.main()
