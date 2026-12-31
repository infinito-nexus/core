from __future__ import annotations

import datetime as dt
import difflib
import unittest

from cli.build.monitoring import DOC, update
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.applications.wazuh.log_sources import (
    uncollected_errors,
    unwritten_unit_errors,
)
from utils.roles.applications.wazuh.monitoring import (
    contract_errors,
    open_list_errors,
    read_roles,
)
from utils.roles.applications.wazuh.rule_numbers import rule_number_errors
from utils.roles.custom import MANIFEST_FILE

from . import PROJECT_ROOT, ROLES_DIR

OPEN_LIST = "tests/lint/ansible/roles/meta/monitoring-open.txt"
OPEN_LIST_CEILING = 1
CONTRACT = (
    "docs/contributing/design/role/services/layout.md describes the key and the steps."
)


class TestMonitoring(unittest.TestCase):
    def assert_none(self, errors: list[str], fix: str) -> None:
        if errors:
            self.fail("\n  " + "\n  ".join(errors) + f"\n\n{fix}")

    def test_every_role_declares_its_monitoring_or_is_listed_as_open(self) -> None:
        listed = read_text(str(PROJECT_ROOT / OPEN_LIST)).split()
        self.assert_none(
            open_list_errors(
                read_roles(ROLES_DIR),
                listed,
                load_yaml_any(str(PROJECT_ROOT / MANIFEST_FILE)),
            ),
            f"Add the key to a role that lacks it, and take a role that has it out of "
            f"{OPEN_LIST}. {CONTRACT}",
        )
        self.assertLessEqual(
            len(listed),
            OPEN_LIST_CEILING,
            f"{OPEN_LIST} only shrinks. Add the key to a new role instead of listing "
            f"it, and lower OPEN_LIST_CEILING when a role leaves the list. {CONTRACT}",
        )

    def test_every_declared_monitoring_follows_the_contract(self) -> None:
        today = dt.datetime.now(dt.UTC).date()
        self.assert_none(
            [
                error
                for role in read_roles(ROLES_DIR)
                for error in contract_errors(role, today)
            ],
            CONTRACT,
        )

    def test_every_role_with_the_logging_template_is_collected(self) -> None:
        self.assert_none(
            uncollected_errors(ROLES_DIR, read_roles(ROLES_DIR)),
            "The lines of a role are collected when it has a compose template and, once "
            f"it declares the key, monitoring.log: stdout. {CONTRACT}",
        )

    def test_every_unit_of_the_platform_is_one_its_role_writes(self) -> None:
        self.assert_none(
            unwritten_unit_errors(ROLES_DIR, read_roles(ROLES_DIR)),
            "Name the system_service_id of the role, or the unit of a package with "
            f"its suffix. {CONTRACT}",
        )

    def test_no_role_metadata_holds_a_rule_number(self) -> None:
        self.assert_none(
            rule_number_errors(ROLES_DIR),
            "Name what is seen instead of the number of the rule that sees it.",
        )

    def test_the_committed_table_matches_the_roles(self) -> None:
        page = read_text(str(PROJECT_ROOT / DOC))
        self.assert_none(
            list(
                difflib.unified_diff(
                    page.splitlines(),
                    update(page, ROLES_DIR).splitlines(),
                    "committed",
                    "rendered",
                    n=0,
                    lineterm="",
                )
            ),
            f"{DOC} is outdated; run make monitoring-table and commit the page.",
        )


if __name__ == "__main__":
    unittest.main()
