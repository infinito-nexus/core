import unittest
from typing import ClassVar

from utils import PROJECT_ROOT

from ._plugin_install import PluginInstall


class TestWebserviceMcp(PluginInstall, unittest.TestCase):
    SCRIPT = PROJECT_ROOT / "roles/web-app-moodle/files/build/install/webservice-mcp.sh"
    PREFIX = "MCP"
    PARENT = "MOODLE_WEBSERVICE_SUBDIR"
    PLUGIN = "public/webservice/mcp"
    FOLDER = "moodle-webservice_mcp-1.2.0"
    FILES: ClassVar[dict] = {"version.php": "new", "classes/server.php": "<?php"}

    def test_the_release_replaces_the_former_plugin_and_leaves_no_download(self):
        self.check_replacement(self.FILES)

    def test_a_failed_download_keeps_the_installed_plugin(self):
        self.check_failed_download()

    def test_the_archive_of_another_plugin_fails_the_build(self):
        self.check_foreign_archive()


if __name__ == "__main__":
    unittest.main()
