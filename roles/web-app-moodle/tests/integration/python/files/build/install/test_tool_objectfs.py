import re
import shutil
import unittest
from typing import ClassVar

from utils import PROJECT_ROOT
from utils.cache.files import read_text

from ._plugin_install import PluginInstall

BUILD = PROJECT_ROOT / "roles/web-app-moodle/files/build"
PATCH = BUILD / "patch/tool-objectfs-path-style.patch"
CLIENT = "classes/local/store/s3/client.php"


def client(sign):
    """Args: sign: "-" for the code before the patch, "+" for the code after it."""
    start, lines = re.search(
        r"@@ -(\d+).*@@\n(.*)", read_text(str(PATCH)), re.DOTALL
    ).groups()
    kept = [line[1:] for line in lines.splitlines() if line[:1] in ("", " ", sign)]
    return "\n" * (int(start) - 1) + "\n".join(kept) + "\n"


@unittest.skipUnless(
    shutil.which("patch"), "the installer runs patch, as the Moodle image does"
)
class TestToolObjectfs(PluginInstall, unittest.TestCase):
    SCRIPT = BUILD / "install/tool-objectfs.sh"
    PREFIX = "OBJECTFS"
    PARENT = "MOODLE_ADMIN_TOOL_SUBDIR"
    PLUGIN = "public/admin/tool/objectfs"
    FOLDER = "moodle-tool_objectfs-MOODLE_404_STABLE"
    FILES: ClassVar[dict] = {"version.php": "new", CLIENT: client("-")}
    ENV: ClassVar[dict] = {"MOODLE_OBJECTFS_PATCH_PATH": str(PATCH)}

    def test_the_release_replaces_the_former_plugin_and_leaves_no_download(self):
        self.check_replacement({**self.FILES, CLIENT: client("+")})

    def test_a_failed_download_keeps_the_installed_plugin(self):
        self.check_failed_download()

    def test_the_archive_of_another_plugin_fails_the_build(self):
        self.check_foreign_archive()

    def test_a_release_the_patch_no_longer_fits_fails_the_build(self):
        for change, code in {
            "upstream sets the option itself": client("+"),
            "upstream rewrote the code around it": client("-").replace("if (", "if (!"),
        }.items():
            with self.subTest(change=change):
                self.pack({**self.FILES, CLIENT: code}, folder=self.FOLDER)
                self.assertNotEqual(self.install().returncode, 0)


if __name__ == "__main__":
    unittest.main()
