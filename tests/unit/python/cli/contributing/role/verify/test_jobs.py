# covers: roles/**
from __future__ import annotations

import json
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from cli.contributing.role.verify import jobs
from cli.meta.ci import matrix
from tests.unit.python.cli.contributing.role.repository._fixtures import fields_of

ROLE = "web-app-notesexample"


def _entry(**overrides: str) -> dict[str, str]:
    return {
        "apps": ROLE,
        "variant": "",
        "mode": "compose",
        "network": "clearnet",
        "priority": "true",
        "id": "1",
        "covered": "0",
        "clone": "false",
        **overrides,
    }


class TestJobList(unittest.TestCase):
    def _list(self, entries: list[dict[str, str]]) -> list[dict[str, str]]:
        with mock.patch.object(matrix, "entries_of", return_value=entries) as built:
            out = jobs.job_list(ROLE)
        self.assertEqual(
            (ROLE, ROLE),
            (built.call_args.kwargs["priority"], built.call_args.kwargs["whitelist"]),
        )
        return out

    def test_only_the_priority_line_enters_the_list(self):
        listed = self._list([_entry(), _entry(priority="false", mode="swarm")])
        self.assertEqual(["compose"], [job["mode"] for job in listed])

    def test_the_keys_the_matrix_withholds_are_dropped(self):
        (job,) = self._list([_entry()])
        self.assertEqual(set(), set(job) & set(matrix.DROPPED))

    def test_the_order_does_not_depend_on_the_discovery_order(self):
        rows = [_entry(variant="1"), _entry(variant="0"), _entry(variant="2")]
        self.assertEqual(self._list(rows), self._list(list(reversed(rows))))


class TestCanonical(unittest.TestCase):
    def test_key_order_does_not_change_the_serialisation(self):
        entry = _entry()
        reordered = dict(reversed(list(entry.items())))
        self.assertEqual(jobs.canonical([entry]), jobs.canonical([reordered]))

    def test_the_serialisation_parses_back_to_the_list(self):
        listed = [_entry(), _entry(variant="1")]
        self.assertEqual(listed, json.loads(jobs.canonical(listed)))


class TestJobListDrift(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "job-list.json"
        self.listed = [_entry(), _entry(variant="1")]

    def _drift(self) -> list[str]:
        with mock.patch.object(jobs, "job_list", return_value=self.listed):
            return jobs.job_list_drift(self.path, ROLE)

    def test_the_artefact_core_recomputes_has_no_drift(self):
        self.path.write_text(jobs.canonical(self.listed), encoding="utf-8")
        self.assertEqual([], self._drift())

    def test_an_artefact_missing_a_job_drifts(self):
        self.path.write_text(jobs.canonical(self.listed[:1]), encoding="utf-8")
        self.assertEqual(["jobs"], fields_of(self._drift()))

    def test_an_artefact_in_another_serialisation_drifts(self):
        self.path.write_text(json.dumps(self.listed, indent=2), encoding="utf-8")
        self.assertEqual(["jobs"], fields_of(self._drift()))

    def test_a_missing_artefact_is_one_error(self):
        self.assertEqual(["jobs"], fields_of(self._drift()))


if __name__ == "__main__":
    unittest.main()
