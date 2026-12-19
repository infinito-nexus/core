from __future__ import annotations

import importlib
import unittest

from utils.update import opentofu

_unit = importlib.import_module("tests.unit.python.utils.update.test_opentofu")
URLS = _unit.URLS
SUMS = _unit.SUMS
UpdateCase = _unit.UpdateCase


class TestBump(UpdateCase):
    def test_the_opentofu_updater_bumps_every_pin(self):
        self.assertEqual(self.repository.main(), 0)
        for root in ("roots/a", "records"):
            self.assertEqual(self.repository.pin(self.repository.role, root), "3.7.0")

    def test_an_eol_role_is_untouched(self):
        self.repository.main()
        for root in ("roots/a", "records"):
            self.assertEqual(self.repository.pin(self.repository.eol, root), "3.6.2")


class TestLock(UpdateCase):
    def test_the_lock_files_follow_the_pins(self):
        self.repository.main()
        locks = [c for c in self.repository.calls() if c[:2] == ["providers", "lock"]]
        self.assertEqual(len(locks), 2)
        for call in locks:
            self.assertEqual(
                call[2:], ["-platform=linux_amd64", "-platform=linux_arm64"]
            )
        self.assertEqual(opentofu.stale_locks(self.repository.root), [])


class TestHostArchitecture(unittest.TestCase):
    run_on = _unit.TestHostArchitecture.run_on

    def test_each_host_fetches_the_tofu_of_its_own_architecture(self):
        for architecture, url in URLS.items():
            with self.subTest(architecture=architecture):
                fetched = self.run_on(architecture, SUMS)
                self.assertEqual(set(fetched), {url.format(version="1.13.9")})


if __name__ == "__main__":
    unittest.main()
