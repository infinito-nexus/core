from __future__ import annotations

import importlib
import unittest

from utils.cache.files import read_text

_unit = importlib.import_module(
    "tests.unit.python.roles.web-svc-logout.test_readme_backchannel_table"
)
COLUMNS = _unit.COLUMNS
README = _unit.README
ROLES_DIR = _unit.ROLES_DIR
answer_findings = _unit.answer_findings
readme_rows = _unit.readme_rows
sso_services = _unit.sso_services
table_rows = _unit.table_rows


class TestBackchannelTableCoversEverySsoRole(unittest.TestCase):
    def setUp(self) -> None:
        self.sso = sso_services(ROLES_DIR)
        self.rows = table_rows(readme_rows(read_text(str(README))), self.sso)

    def test_every_row_answers_yes_or_no_and_leaves_nothing_to_verify(self) -> None:
        self.assertEqual(answer_findings(self.rows), [])

    def test_a_pending_marker_in_any_cell_and_any_case_is_caught(self) -> None:
        for index in range(1, COLUMNS):
            for marker in ("to verify", "To Verify", "TBD", "yes? TBD"):
                with self.subTest(cell=index, marker=marker):
                    rows = dict(self.rows)
                    cells = list(rows["web-app-grafana"])
                    cells[index] = marker
                    rows["web-app-grafana"] = cells
                    expected = [f"web-app-grafana: cell {index} is left pending"]
                    if index == 2 and not marker.startswith("yes"):
                        expected.insert(
                            0,
                            f"web-app-grafana: back-channel cell {marker!r} "
                            "answers neither yes nor no",
                        )
                    self.assertEqual(answer_findings(rows), expected)

    def test_an_answer_in_another_case_still_counts(self) -> None:
        rows = dict(self.rows)
        cells = list(rows["web-app-grafana"])
        cells[2] = "No, " + cells[2].removeprefix("no, ")
        rows["web-app-grafana"] = cells
        self.assertEqual(answer_findings(rows), [])


if __name__ == "__main__":
    unittest.main()
