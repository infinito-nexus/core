# covers: roles/sys-svc-wazuh-agent/files/python/mark.py
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

from tests.utils.wazuh.relay import PROXY, ROLE, access

SPEC = importlib.util.spec_from_file_location("mark", ROLE / "files/python/mark.py")
mark = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mark)
FIELD, MARKER = "NAME_OF_THE_APPLICATION", "infinito-marker-0123456789abcdef"
APPLICATION = "web-app-pixelfed"


class TestTheStationsOfAMarker(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name, "state.json")
        self.host = mark.Host(
            {
                "marker": MARKER,
                "field": FIELD,
                "proxy": PROXY,
                "state": str(self.state),
                "sent": {APPLICATION: {"received": 3, "passed": 1}},
            }
        )

    def journalled(self, *entries: tuple[str | list[str], str]) -> set[str]:
        """
        Args:
            entries: application and message of each line of the journal, a
                list for a line that names several applications.

        Returns:
            The applications the program reads out of them.
        """
        lines = [json.dumps({FIELD: name, "MESSAGE": text}) for name, text in entries]
        shown = SimpleNamespace(stdout="\n".join(lines))
        with unittest.mock.patch.object(mark, "run", return_value=shown):
            return self.host.journalled()

    def test_a_request_belongs_to_the_application_it_was_for(self) -> None:
        request = f"GET /{MARKER} HTTP/1.1"
        self.assertEqual(
            {APPLICATION, "web-app-matomo"},
            self.journalled(
                (PROXY, access(APPLICATION, request)),
                ("web-app-matomo", f"hello {MARKER}"),
            ),
        )

    def test_a_line_may_name_two_applications(self) -> None:
        both = [APPLICATION, "svc-swarm-node"]
        self.assertEqual(set(both), self.journalled((both, MARKER)))

    def test_a_visitor_cannot_answer_for_another_application(self) -> None:
        forged = access(APPLICATION, f'GET /{MARKER}"web-app-other" "-" "-" HTTP/1.1')
        self.assertEqual({APPLICATION}, self.journalled((PROXY, forged)))

    def test_the_last_station_follows_from_what_each_one_counted(self) -> None:
        for counted, journalled, station in (
            ({"received": 4, "sent": 2}, set(), mark.WRITTEN),
            ({"received": 3, "sent": 1}, {APPLICATION}, mark.JOURNAL),
            ({"received": 4, "sent": 1}, {APPLICATION}, mark.READ),
            ({"received": 4, "sent": 2}, {APPLICATION}, mark.SENT),
        ):
            with self.subTest(station=station):
                held = {"applications": {APPLICATION: counted}}
                self.state.write_text(json.dumps(held))
                found, command = self.host.follow(APPLICATION, journalled)
                self.assertEqual(station, found)
                self.assertTrue(command)


if __name__ == "__main__":
    unittest.main()
