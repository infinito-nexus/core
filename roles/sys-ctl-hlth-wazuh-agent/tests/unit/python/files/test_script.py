# covers: roles/sys-ctl-hlth-wazuh-agent/files/python/script.py
from __future__ import annotations

import importlib.util
import json
import os
import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/sys-ctl-hlth-wazuh-agent/files/python/script.py"
SPEC = importlib.util.spec_from_file_location("wazuh_agent_check", SCRIPT)
script = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(script)
SETTINGS = {"application": "check", "period": 900, "grace": 600}


class TestAProblemHasToLast(unittest.TestCase):
    def test_only_what_both_looks_find_is_a_problem(self) -> None:
        looks = iter((["stopped", "frozen"], ["frozen", "new"]))
        with unittest.mock.patch.object(script.time, "sleep") as slept:
            self.assertEqual(["frozen"], script.lasting(lambda: next(looks), 30))
        slept.assert_called_once_with(30)

    def test_a_healthy_host_is_looked_at_once(self) -> None:
        with unittest.mock.patch.object(script.time, "sleep") as slept:
            self.assertEqual([], script.lasting(list, 30))
        slept.assert_not_called()


class TestAMarkerMayTakeAWhile(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for host in ("node-1", "node-2"):
            path = Path(tmp.name, host)
            path.write_text("")
            os.utime(path, (0, 0))
        self.manager = {"hosts": tmp.name, "search": "search"}
        self.now = 900.0
        for name, stand_in in {"time": lambda: self.now, "sleep": self._wait}.items():
            patched = unittest.mock.patch.object(script.time, name, stand_in)
            patched.start()
            self.addCleanup(patched.stop)

    def _wait(self, seconds: float) -> None:
        self.now += seconds

    def problems(self, arrivals: dict[str, float]) -> list[str]:
        """
        Args:
            arrivals: when Wazuh stores the marker of a host.

        Returns:
            What the check reports.
        """

        def search(*_: object, **__: object) -> str:
            hits = [
                {"_source": {"message": f"{script.GREETING}{host}"}}
                for host, second in arrivals.items()
                if second <= self.now
            ]
            return f"{json.dumps({'hits': {'hits': hits}})}200"

        with unittest.mock.patch.object(script, "run", search):
            return script.marker_problems(SETTINGS, self.manager)

    def test_a_marker_that_comes_within_its_grace_is_no_problem(self) -> None:
        self.assertEqual([], self.problems({"node-1": 900, "node-2": 1400}))
        self.assertLess(self.now, 1500)

    def test_a_marker_that_comes_later_names_its_host(self) -> None:
        self.assertEqual(
            ["Wazuh hears nothing from node-2"],
            self.problems({"node-1": 900, "node-2": 1600}),
        )


if __name__ == "__main__":
    unittest.main()
