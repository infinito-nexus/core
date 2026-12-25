import io
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-mediawiki/files/install/extension.sh"
STUBS = Path(__file__).parent / "fixtures"


class TestExtension(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        for name in ("container", "chown"):
            (self.root / name).symlink_to(STUBS / f"{name}.sh")
        self.scratch = self.root / "scratch"
        self.scratch.mkdir()
        self.log = self.root / "calls.log"
        self.tarball = self.root / "node" / "PluggableAuth.tar.gz"
        self.tarball.parent.mkdir()
        self.target = self.root / "html" / "extensions" / "PluggableAuth"
        self.script = read_text(str(SCRIPT))
        self.assertIn("/tmp/", self.script)
        self.script = self.script.replace("/tmp/", f"{self.scratch}/")

    def pack(self, *files):
        with tarfile.open(self.tarball, "w:gz") as archive:
            for name in files:
                archive.addfile(
                    tarfile.TarInfo(f"PluggableAuth-REL1_43/{name}"), io.BytesIO()
                )

    def install(self):
        done = subprocess.run(
            ["bash", "-c", self.script],
            env={
                **os.environ,
                "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(self.log),
                "EXT_NAME": "PluggableAuth",
                "EXT_TARBALL": str(self.tarball),
                "MEDIAWIKI_HTML_DIR": str(self.root / "html"),
                "MEDIAWIKI_USER": "www-data",
                "MW_CID": "mediawiki",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, done.stdout.strip()

    def installed(self):
        return sorted(path.name for path in self.target.iterdir())

    def test_an_extension_is_unpacked_once_and_belongs_to_the_web_server(self):
        self.pack("extension.json", "README.md")
        self.assertEqual(self.install(), (0, "INSTALLED:PluggableAuth"))
        self.assertEqual(self.installed(), ["README.md", "extension.json"])
        calls = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        self.assertEqual(calls, [f"chown -R www-data:www-data {self.target}"])
        self.assertEqual(list(self.scratch.iterdir()), [])
        self.pack("extension.json", "NEWS.md")
        self.assertEqual(self.install(), (0, "PRESENT:PluggableAuth"))
        self.assertEqual(self.installed(), ["README.md", "extension.json"])
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_a_folder_without_an_extension_in_it_is_filled_afresh(self):
        self.target.mkdir(parents=True)
        (self.target / "leftover.php").touch()
        self.pack("extension.json")
        self.assertEqual(self.install(), (0, "INSTALLED:PluggableAuth"))
        self.assertEqual(self.installed(), ["extension.json"])

    def test_an_answer_that_is_no_archive_fails_and_the_next_run_installs(self):
        self.tarball.write_bytes(b"<html>rate limited</html>")
        code, output = self.install()
        self.assertNotEqual(code, 0)
        self.assertEqual(output, "")
        self.pack("extension.json")
        self.assertEqual(self.install(), (0, "INSTALLED:PluggableAuth"))


if __name__ == "__main__":
    unittest.main()
