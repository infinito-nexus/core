# covers: utils/cache/role/defaults.py utils/cache/applications.py meta/categories.yml roles/*/meta/** roles/*/vars/main.yml
"""The defaults of the real roles, shared between two plays."""

from __future__ import annotations

import os
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from utils.cache import ROLES_DIR, applications, parsed
from utils.cache import yaml as yaml_cache
from utils.cache.forks import Reports
from utils.cache.role import defaults
from utils.tests.caches import reset_caches


class TestTheRealRoles(unittest.TestCase):
    def setUp(self) -> None:
        reset_caches(files_changed=True)
        self.addCleanup(reset_caches, files_changed=True)

    def test_every_file_the_build_reads_is_watched(self) -> None:
        with mock.patch.dict(yaml_cache._CACHE, clear=True):
            applications._build_application_defaults(ROLES_DIR)
            read = set(yaml_cache._CACHE)
        self.assertTrue(read)
        watched = {
            (str(Path(path).resolve()), changed, size)
            for path, changed, size in defaults.sources(ROLES_DIR)
        }
        self.assertEqual(set(), read - watched)

    def test_the_second_play_builds_nothing_and_reads_the_same(self) -> None:
        play = Reports()
        play.parent = os.getpid()
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(defaults, "REPORTS", play))
        self.enterContext(mock.patch.dict(os.environ, {parsed.FOLDER: folder}))
        built = applications.get_application_defaults()

        reset_caches(files_changed=True)
        with mock.patch.object(applications, "_build_application_defaults") as build:
            self.assertEqual(built, applications.get_application_defaults())
        build.assert_not_called()


if __name__ == "__main__":
    unittest.main()
