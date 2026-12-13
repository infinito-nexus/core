from __future__ import annotations

import importlib
import os
import unittest
import unittest.mock as mock
from typing import TYPE_CHECKING

from utils.install import codex as codex_mod

if TYPE_CHECKING:
    from pathlib import Path

_unit = importlib.import_module("tests.unit.python.utils.install.test_codex")

_PIN = _unit._PIN
_repo = _unit._repo
FIXTURES = _unit.FIXTURES
_Scratch = _unit._Scratch


def _program(directory: Path, name: str, fixture: str) -> None:
    path = directory / name
    path.unlink(missing_ok=True)
    path.symlink_to(FIXTURES / f"{fixture}.sh")


class TestInstalledVersion(_Scratch, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.caller_home = self.root / "caller-home"
        self.caller_home.mkdir()
        os.environ["PATH"] = f"{self.bin}{os.pathsep}{os.environ['PATH']}"
        os.environ["CODEX_HOME"] = str(self.caller_home)

    def test_reports_the_version_codex_prints(self) -> None:
        _program(self.bin, "codex", "touches_home")
        self.assertEqual(codex_mod.installed_version(), "9.8.7")
        self.assertEqual(list(self.caller_home.iterdir()), [])

    def test_a_failing_probe_reports_nothing(self) -> None:
        _program(self.bin, "codex", "fails")
        self.assertEqual(codex_mod.installed_version(), "")

    def test_a_hanging_probe_reports_nothing(self) -> None:
        _program(self.bin, "codex", "hangs")
        with mock.patch.object(codex_mod, "PROBE_TIMEOUT_SECONDS", 0.2):
            self.assertEqual(codex_mod.installed_version(), "")


class TestEnsurePublished(_Scratch, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        os.environ["PATH"] = f"{self.bin}{os.pathsep}{os.environ['PATH']}"

    def _check(self) -> str:
        with self.assertRaises(codex_mod.CodexInstallError) as caught:
            codex_mod.ensure_published("client", "1.0.0")
        return str(caught.exception)

    def test_a_published_pin_passes(self) -> None:
        _program(self.bin, "npm", "npm/published")
        codex_mod.ensure_published("client", "1.0.0")

    def test_an_unreachable_registry_names_the_network_cause(self) -> None:
        _program(self.bin, "npm", "npm/unreachable")
        message = self._check()
        self.assertIn("cannot resolve client@1.0.0 through its registry", message)
        self.assertIn("ENOTFOUND", message)

    def test_a_silent_registry_names_the_network_cause(self) -> None:
        _program(self.bin, "npm", "npm/silent")
        with mock.patch.object(codex_mod, "PROBE_TIMEOUT_SECONDS", 0.2):
            message = self._check()
        self.assertIn("cannot reach its registry", message)

    def test_a_version_missing_upstream_is_refused(self) -> None:
        _program(self.bin, "npm", "npm/unpublished")
        self.assertIn("client@1.0.0 is not published", self._check())


class TestEnsureCodexPresent(_Scratch, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.repo = _repo(self.root, codex_mod.ROLE, _PIN)
        for name in ("ensure_npm_present", "ensure_published"):
            patcher = mock.patch.object(codex_mod, name)
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)

    def test_a_client_whose_probe_fails_is_reinstalled(self) -> None:
        os.environ["PATH"] = f"{self.bin}{os.pathsep}{os.environ['PATH']}"
        _program(self.bin, "codex", "broken")

        def install(_spec: str) -> None:
            _program(self.bin, "codex", "at_pin")

        with mock.patch.object(
            codex_mod, "npm_install_global", side_effect=install
        ) as installer:
            codex_mod.ensure_codex_present(self.repo)
        installer.assert_called_once_with("@openai/codex@0.166.0")


if __name__ == "__main__":
    unittest.main()
