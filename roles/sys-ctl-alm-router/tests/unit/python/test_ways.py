from __future__ import annotations

import unittest
from copy import deepcopy

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_DEFAULTS_MAIN, ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
MATRIX = {
    "ALARM_MATRIX_URL": "https://matrix.example",
    "ALARM_MATRIX_TOKEN": "token",
    "ALARM_MATRIX_ROOM": "!room:example",
}


def _load(role: str, file: str) -> object:
    return load_yaml_any(ROLES / role / file)


def _trusted(value: object) -> object:
    if isinstance(value, str):
        return trust_as_template(value)
    if isinstance(value, dict):
        return {key: _trusted(entry) for key, entry in value.items()}
    return [_trusted(entry) for entry in value] if isinstance(value, list) else value


def _render(expression: str, variables: dict) -> object:
    templar = Templar(loader=DataLoader(), variables=_trusted(variables))
    return templar.template(trust_as_template(expression))


class TestWays(unittest.TestCase):
    def setUp(self) -> None:
        own = _load("sys-ctl-alm-router", ROLE_FILE_VARS_MAIN)
        credentials = deepcopy(own["ALARM_ROUTER_CREDENTIALS"])
        credentials["telegram"]["url"] = "https://telegram.example"
        self.ways = own["ALARM_ROUTER_WAYS"]
        self.variables = {
            **_load("sys-ctl-alm-router", ROLE_FILE_DEFAULTS_MAIN),
            "ALARM_ROUTER_CREDENTIALS": credentials,
        }

    def test_a_way_exists_only_with_all_of_its_settings(self) -> None:
        cases = [
            ({}, []),
            ({"TELEGRAM_BOT_TOKEN": "1:x"}, []),
            ({"TELEGRAM_BOT_TOKEN": "1:x", "TELEGRAM_CHAT_ID": 42}, ["telegram"]),
            (MATRIX, ["matrix"]),
            ({**MATRIX, "ALARM_MATRIX_ROOM": " "}, []),
        ]
        for given, expected in cases:
            with self.subTest(given=sorted(given)):
                found = _render(self.ways, {**self.variables, **given})
                self.assertEqual(list(found), expected)

    def test_a_level_may_name_only_ways_that_exist(self) -> None:
        tasks = _load("sys-ctl-alm-router", "tasks/00_core.yml")
        conditions = next(
            task["ansible.builtin.assert"]["that"]
            for task in tasks
            if "ansible.builtin.assert" in task
        )

        def holds(levels: dict) -> bool:
            ways = {"matrix": {"url": "u", "token": "t", "to": "r"}}
            variables = {"ALARM_ROUTER_LEVELS": levels, "ALARM_ROUTER_WAYS": ways}
            return all(_render(f"{{{{ {line} }}}}", variables) for line in conditions)

        rest = {"ways": ["mail", "matrix"]}
        self.assertTrue(holds({"error": rest}))
        self.assertTrue(
            holds({"info": {"units": ["x"], "ways": ["mail"]}, "error": rest})
        )
        self.assertFalse(holds({"error": {"ways": ["telegram"]}}))
        self.assertFalse(holds({"error": {"ways": []}}))
        self.assertFalse(holds({"error": rest, "info": rest}))


if __name__ == "__main__":
    unittest.main()
