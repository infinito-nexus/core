# covers: utils/cache/role/defaults.py utils/cache/parsed.py
"""Unit tests for the role defaults the plays of a test run share."""

from __future__ import annotations

import os
import unittest
import unittest.mock
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.cache import parsed
from utils.cache.forks import Reports
from utils.cache.role import defaults
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

DEFAULTS = {"web-app-a": {"services": {"a": {"enabled": True}}}}


class TestSharedDefaults(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(TemporaryDirectory()))
        root = Path(self.enterContext(TemporaryDirectory()))
        self.roles = root / "roles"
        self.meta = self.roles / "web-app-a" / "meta"
        (self.meta / "addons").mkdir(parents=True)
        (self.roles / "web-app-a" / "vars").mkdir()
        (self.roles / "README.md").write_text("no role", encoding="utf-8")
        self.categories = root / "categories.yml"
        self.play = Reports()
        self.play.parent = os.getpid()
        for name, value in (
            ("ROLES_DIR", self.roles),
            ("REPORTS", self.play),
            ("categories_file", lambda: self.categories),
        ):
            self.enterContext(unittest.mock.patch.object(defaults, name, value))
        self.enterContext(
            unittest.mock.patch.dict(os.environ, {parsed.FOLDER: str(self.folder)})
        )
        self.build = unittest.mock.Mock(return_value=DEFAULTS)

    def shared(self) -> dict:
        return defaults.shared_defaults(self.roles, self.build)

    def test_the_next_play_reads_what_the_first_one_built(self) -> None:
        self.assertEqual(DEFAULTS, self.shared())
        self.assertEqual(DEFAULTS, self.shared())
        self.build.assert_called_once_with(self.roles)

    def test_a_file_that_appears_changes_or_goes_builds_again(self) -> None:
        self.shared()
        for path in (
            self.categories,
            self.meta / "services.yml",
            self.meta / "addons" / "b.yml",
            self.roles / "web-app-a" / ROLE_FILE_VARS_MAIN,
        ):
            for change in (
                partial(path.write_text, "a: 1", encoding="utf-8"),
                partial(path.write_text, "a: 123", encoding="utf-8"),
                path.unlink,
            ):
                with self.subTest(path=path.name):
                    before = defaults.sources(self.roles)
                    change()
                    self.assertNotEqual(before, defaults.sources(self.roles))
        self.build.reset_mock()
        (self.meta / "services.yml").write_text("a: 1", encoding="utf-8")
        self.shared()
        self.build.assert_called_once_with(self.roles)

    def test_a_link_without_a_target_hides_no_other_file(self) -> None:
        for number in range(8):
            (self.meta / f"{number}.yml").write_text("a: 1", encoding="utf-8")
        before = defaults.sources(self.roles)
        for number in range(8):
            (self.meta / f".#{number}.yml").symlink_to("gone")
        self.assertEqual(before, defaults.sources(self.roles))

    def test_nothing_is_shared_outside_of_a_play_of_a_test_run(self) -> None:
        for title, change in (
            ("a test", lambda: setattr(self.play, "parent", None)),
            ("production", lambda: os.environ.pop(parsed.FOLDER)),
            ("other roles", lambda: setattr(defaults, "ROLES_DIR", self.folder)),
        ):
            with (
                self.subTest(title),
                unittest.mock.patch.object(self.play, "parent", self.play.parent),
                unittest.mock.patch.dict(os.environ),
                unittest.mock.patch.object(defaults, "ROLES_DIR", self.roles),
            ):
                change()
                self.build.reset_mock()
                self.shared()
                self.shared()
                self.assertEqual(2, self.build.call_count)
                self.assertEqual([], list(self.folder.iterdir()))


if __name__ == "__main__":
    unittest.main()
