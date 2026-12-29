# covers: roles/**
from __future__ import annotations

import functools
import io
import json
import unittest
from contextlib import redirect_stdout

from cli.administration.inventory.validate.applications import (
    RoleContract,
    compare_application_keys,
    read_contract,
)
from cli.meta.ci.carry.upgrade import POSTGRES, main, upgrade_applications
from plugins.filter.merge.with_defaults import merge_with_defaults
from utils.cache.files import PROJECT_ROOT
from utils.roles.entity.name import entity_name


@functools.cache
def _contract() -> RoleContract:
    return read_contract(str(PROJECT_ROOT / "roles"))


def _contract_errors(overrides: dict) -> list[str]:
    return compare_application_keys(overrides, "upgrade", _contract())


def _confirmed(applications: dict) -> set[object]:
    upgrade = applications[POSTGRES]["services"][entity_name(POSTGRES)]["upgrade"]
    return {upgrade["backup_confirmed"], upgrade["move_major"]}


def _printed(payload: str) -> dict:
    out = io.StringIO()
    with redirect_stdout(out):
        main([payload])
    return json.loads(out.getvalue())


class TestUpgradeApplications(unittest.TestCase):
    def test_the_overrides_name_only_keys_the_roles_declare(self) -> None:
        self.assertEqual(_contract_errors(upgrade_applications()), [])

    def test_negative_control_a_misspelt_key_breaks_the_contract(self) -> None:
        misspelt = {
            POSTGRES: {
                "services": {
                    entity_name(POSTGRES): {"upgrade": {"backup_confirmd": True}}
                }
            }
        }
        self.assertNotEqual(_contract_errors(misspelt), [])

    def test_the_overrides_win_over_defaults_that_confirm_nothing(self) -> None:
        unconfirmed = {"backup_confirmed": False, "move_major": False}
        defaults = {
            POSTGRES: {"services": {entity_name(POSTGRES): {"upgrade": unconfirmed}}}
        }
        self.assertEqual(
            _confirmed(merge_with_defaults(defaults, upgrade_applications())), {True}
        )


class TestMain(unittest.TestCase):
    def test_the_caller_vars_survive_beside_the_overrides(self) -> None:
        printed = _printed('{"DEPLOY_IS_UPDATE": false}')
        self.assertIs(printed["DEPLOY_IS_UPDATE"], False)
        self.assertEqual(printed["applications"], upgrade_applications())

    def test_a_vars_value_that_is_no_object_is_refused(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            main(["[]"])
        self.assertNotEqual(raised.exception.code, 0)

    def test_a_vars_value_that_is_no_json_is_refused(self) -> None:
        with self.assertRaises(SystemExit) as raised:
            main(["{"])
        self.assertNotEqual(raised.exception.code, 0)


if __name__ == "__main__":
    unittest.main()
