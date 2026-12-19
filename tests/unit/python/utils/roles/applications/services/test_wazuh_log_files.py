from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from utils.roles.applications.services.wazuh.log_files import (
    log_file_errors,
    log_file_sources,
)
from utils.roles.mapping import ROLE_FILE_META_VOLUMES


class TestLogFiles(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.roles = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def _volumes(self, text):
        path = self.roles / "web-app-decidim" / ROLE_FILE_META_VOLUMES
        path.parent.mkdir(parents=True)
        path.write_text(text)

    def test_the_docker_name_and_the_patterns_of_a_volume(self):
        self._volumes(
            "logs:\n  type: volume\n  name: decidim_logs\n  log_files: [production.log, '*.json']\n"
        )
        self.assertEqual(
            log_file_sources(self.roles, "web-app-decidim"),
            [
                {
                    "volume": "decidim_logs",
                    "pattern": "production.log",
                    "rotate": False,
                },
                {"volume": "decidim_logs", "pattern": "*.json", "rotate": False},
            ],
        )
        self.assertEqual(log_file_errors(self.roles), [])

    def test_log_rotate_marks_the_files_the_host_rotates(self):
        self._volumes(
            "logs:\n  type: volume\n  log_rotate: true\n  log_files: [access.log]\n"
        )
        self.assertTrue(log_file_sources(self.roles, "web-app-decidim")[0]["rotate"])
        self.assertEqual(log_file_errors(self.roles), [])

    def test_log_rotate_without_log_files_or_not_a_boolean_fails(self):
        self._volumes(
            "a:\n  type: volume\n  log_rotate: true\nb:\n  type: volume\n  log_rotate: 'yes'\n  log_files: [x.log]\n"
        )
        self.assertEqual(len(log_file_errors(self.roles)), 2)

    def test_a_volume_without_a_name_gets_the_compose_name(self):
        self._volumes("logs:\n  type: volume\n  log_files: [app.log]\n")
        self.assertEqual(
            log_file_sources(self.roles, "web-app-decidim")[0]["volume"], "decidim_logs"
        )

    def test_a_role_without_log_files_declares_none(self):
        self.assertEqual(log_file_sources(self.roles, "web-app-decidim"), [])

    def test_a_pattern_outside_the_volume_fails(self):
        for pattern in ("/etc/passwd", "../other/app.log"):
            with self.subTest(pattern=pattern):
                tmp = tempfile.TemporaryDirectory()
                self.roles = Path(tmp.name)
                self._volumes(f"logs:\n  type: volume\n  log_files: ['{pattern}']\n")
                self.assertTrue(log_file_errors(self.roles))
                tmp.cleanup()

    def test_log_files_on_a_bind_or_an_empty_list_fail(self):
        self._volumes(
            "conf:\n  type: bind\n  source: /x\n  log_files: [a.log]\nlogs:\n  type: volume\n  log_files: []\n"
        )
        self.assertEqual(len(log_file_errors(self.roles)), 2)


if __name__ == "__main__":
    unittest.main()
