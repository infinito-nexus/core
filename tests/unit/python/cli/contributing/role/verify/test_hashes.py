from __future__ import annotations

import unittest

from cli.contributing.role.repository.pin import Core
from cli.contributing.role.repository.render import CALLER, PIN_FILE
from cli.contributing.role.verify.hashes import caller_drift, read_pin
from tests.unit.python.cli.contributing.role.repository._fixtures import (
    APPLICATION,
    CORE,
    OTHER_COMMIT,
    RepositoryCase,
    fields_of,
    manifest,
)


class RenderedCase(RepositoryCase):
    def setUp(self) -> None:
        super().setUp()
        self.parsed = manifest(APPLICATION)
        self.root = self.render(self.parsed)

    def drift(self, core: Core | None = None) -> list[str]:
        return caller_drift(self.root, self.parsed.role, core or self.parsed.core)

    def rewrite(self, relative, old: str, new: str) -> None:
        path = self.root / relative
        text = path.read_text(encoding="utf-8")  # nocheck: cache-read
        self.assertIn(old, text)
        path.write_text(text.replace(old, new), encoding="utf-8")


class TestReadPin(RenderedCase, unittest.TestCase):
    def test_a_rendered_pin_reads_back_as_the_manifest_core(self):
        self.assertEqual((self.parsed.core, []), read_pin(self.root))

    def test_a_missing_pin_is_one_error_and_no_core(self):
        (self.root / PIN_FILE).unlink()
        core, errors = read_pin(self.root)
        self.assertEqual((None, [PIN_FILE]), (core, fields_of(errors)))

    def test_every_broken_pin_is_refused(self):
        cases = {
            "commit": (CORE["commit"], "abc"),
            "version": (CORE["version"], "main"),
            "repository": (CORE["repository"], "https://example.org/fork"),
            "unknown field": ("core:", "extra: 1\ncore:"),
            "no mapping": ("core:", "- core:"),
        }
        for case, (old, new) in cases.items():
            with self.subTest(case=case):
                self.setUp()
                self.rewrite(PIN_FILE, old, new)
                core, errors = read_pin(self.root)
                self.assertEqual((None, True), (core, bool(errors)))


class TestCallerDrift(RenderedCase, unittest.TestCase):
    def test_a_rendered_caller_has_no_drift(self):
        self.assertEqual([], self.drift())

    def test_an_edited_caller_drifts_its_sha256_only(self):
        self.rewrite(CALLER, "permissions:", "concurrency: x\npermissions:")
        self.assertEqual(["caller"], fields_of(self.drift()))

    def test_a_caller_on_another_commit_drifts_uses_and_sha256(self):
        self.rewrite(CALLER, CORE["commit"], OTHER_COMMIT)
        self.assertEqual(["uses", "caller"], fields_of(self.drift()))

    def test_a_pin_on_another_commit_drifts_uses_and_sha256(self):
        moved = Core(CORE["repository"], CORE["version"], OTHER_COMMIT)
        self.assertEqual(["uses", "caller"], fields_of(self.drift(moved)))

    def test_a_pin_on_another_version_drifts_the_sha256(self):
        moved = Core(CORE["repository"], "v17.0.1", CORE["commit"])
        self.assertEqual(["caller"], fields_of(self.drift(moved)))

    def test_a_caller_for_another_role_drifts_the_sha256(self):
        drift = caller_drift(self.root, "web-app-notesother", self.parsed.core)
        self.assertEqual(["caller"], fields_of(drift))

    def test_a_missing_caller_is_one_error(self):
        (self.root / CALLER).unlink()
        self.assertEqual(["caller"], fields_of(self.drift()))


if __name__ == "__main__":
    unittest.main()
