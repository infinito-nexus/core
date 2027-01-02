from __future__ import annotations

import importlib
import os
import unittest
import unittest.mock as mock

from tests.utils.unprivileged import unprivileged

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.provision.test_hardening"
)
hardening = _unit.hardening


class TestCloseOpen(unittest.TestCase):
    setUp = _unit.TestCloseOpen.setUp
    close_open = _unit.TestCloseOpen.close_open
    hidden_findings = _unit.TestCloseOpen.hidden_findings

    @unprivileged
    def test_negative_control_without_the_check_a_hidden_directory_stays_open(self):
        with mock.patch.object(hardening, "hidden", return_value=[]):
            findings = self.hidden_findings()
        if os.access(self.base / "srv", os.R_OK):
            self.skipTest("this process lists a 0311 directory, so no walk misses it")
        self.assertEqual(
            findings, [f"{self.base / 'srv' / 'drop'} stays writable for every uid"]
        )


if __name__ == "__main__":
    unittest.main()
