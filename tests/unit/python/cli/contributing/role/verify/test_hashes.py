# covers: group_vars/all/08_networks.yml roles/** templates/roles/licenses/** templates/roles/repository/** templates/roles/skeleton/**
from __future__ import annotations

import unittest

from cli.contributing.role.repository import render as render_module
from cli.contributing.role.repository.pin import PIN_FILE, Core
from cli.contributing.role.repository.render import CALLER
from cli.contributing.role.verify.hashes import caller_drift, pinned_template, read_pin
from tests.unit.python.cli.contributing.role.repository._fixtures import (
    APPLICATION,
    COMMIT,
    CORE,
    OTHER_COMMIT,
    RepositoryCase,
    fields_of,
    manifest,
)
from utils.cache import PROJECT_ROOT
from utils.cache.files import read_text


class RenderedCase(RepositoryCase):
    def setUp(self) -> None:
        super().setUp()
        self.parsed = manifest(APPLICATION)
        self.root = self.render(self.parsed)

    def drift(self, core: Core | None = None) -> list[str]:
        return caller_drift(
            self.root,
            self.parsed.role,
            core or self.parsed.core,
            self.templates[COMMIT],
        )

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
        drift = caller_drift(
            self.root, "web-app-notesother", self.parsed.core, self.templates[COMMIT]
        )
        self.assertEqual(["caller"], fields_of(drift))

    def test_a_missing_caller_is_one_error(self):
        (self.root / CALLER).unlink()
        self.assertEqual(["caller"], fields_of(self.drift()))


class TestOlderRelease(RenderedCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        older = self.templates[COMMIT].replace(
            "permissions:", "concurrency: x\npermissions:"
        )
        self.assertNotEqual(older, self.templates[COMMIT])
        self.templates[COMMIT] = older
        variables = render_module.context(self.parsed)
        text = render_module.environment(render_module.TEMPLATE_DIR).from_string(older)
        (self.root / CALLER).write_text(text.render(**variables), encoding="utf-8")

    def test_a_caller_rendered_by_its_pinned_release_has_no_drift(self):
        template, missing = pinned_template(self.root, self.parsed.core)
        self.assertEqual([], missing)
        self.assertEqual(
            [], caller_drift(self.root, self.parsed.role, self.parsed.core, template)
        )

    def test_the_template_of_this_checkout_flags_it(self):
        current = read_text(str(PROJECT_ROOT / render_module.CALLER_TEMPLATE))
        drift = caller_drift(self.root, self.parsed.role, self.parsed.core, current)
        self.assertEqual(["caller"], fields_of(drift))

    def test_a_pinned_commit_the_checkout_lacks_is_a_pin_error(self):
        moved = Core(CORE["repository"], CORE["version"], OTHER_COMMIT)
        template, missing = pinned_template(self.root, moved)
        self.assertEqual((None, ["pin"]), (template, fields_of(missing)))


if __name__ == "__main__":
    unittest.main()
