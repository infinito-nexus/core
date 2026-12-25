import unittest
from typing import ClassVar

from utils import PROJECT_ROOT

from ._plugin_install import PluginInstall


class TestAuthOidc(PluginInstall, unittest.TestCase):
    SCRIPT = PROJECT_ROOT / "roles/web-app-moodle/files/build/install/auth-oidc.sh"
    PREFIX = "OIDC"
    PARENT = "MOODLE_AUTH_SUBDIR"
    PLUGIN = "public/auth/oidc"
    FOLDER = "moodle-auth_oidc-MOODLE_503_STABLE"
    FILES: ClassVar[dict] = {
        "version.php": "new",
        "classes/loginflow/base.php": "<?php",
    }

    def test_the_release_replaces_the_former_plugin_and_leaves_no_download(self):
        self.check_replacement(self.FILES)

    def test_a_failed_download_keeps_the_installed_plugin(self):
        self.check_failed_download()

    def test_the_archive_of_another_plugin_fails_the_build(self):
        self.check_foreign_archive()


if __name__ == "__main__":
    unittest.main()
