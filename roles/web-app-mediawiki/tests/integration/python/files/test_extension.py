import io
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-mediawiki/files/install/extension.sh"
FIXTURES = Path(__file__).parent / "fixtures"
MANIFEST = b'{"name": "AWS"}'


class TestInstallExtension(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.html_dir = self.root / "html"
        self.container_tmp = self.root / "container-tmp"
        self.log = self.root / "verbs.log"
        self.tarball = self.root / "download" / "AWS.tar.gz"
        stubs = self.root / "bin"
        for directory in (
            self.html_dir / "extensions",
            self.container_tmp,
            self.tarball.parent,
            stubs,
        ):
            directory.mkdir(parents=True)
        (stubs / "container").symlink_to(FIXTURES / "container.sh")
        (stubs / "chown").symlink_to("/bin/true")
        with tarfile.open(self.tarball, "w:gz") as bundle:
            member = tarfile.TarInfo("mediawiki-extensions-AWS/extension.json")
            member.size = len(MANIFEST)
            bundle.addfile(member, io.BytesIO(MANIFEST))
        self.env = {
            "PATH": f"{stubs}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_CONTAINER_TMP": str(self.container_tmp),
            "EXT_NAME": "AWS",
            "EXT_TARBALL": str(self.tarball),
            "MEDIAWIKI_HTML_DIR": str(self.html_dir),
            "MEDIAWIKI_USER": "www-data",
            "MW_CID": "mediawiki",
        }

    def install(self) -> str:
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            env=self.env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout.strip()

    def test_the_tarball_is_unpacked_once_and_leaves_no_copy_behind(self) -> None:
        self.assertEqual(self.install(), "INSTALLED:AWS")
        manifest = self.html_dir / "extensions" / "AWS" / "extension.json"
        unpacked = manifest.read_bytes()  # nocheck: cache-read tempdir
        self.assertEqual(unpacked, MANIFEST)
        self.assertEqual(self.install(), "PRESENT:AWS")
        self.assertEqual(list(self.container_tmp.iterdir()), [])

    def test_the_tarball_needs_no_container_cp(self) -> None:
        self.install()
        verbs = self.log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
        self.assertEqual(set(verbs.split()), {"exec"})


if __name__ == "__main__":
    unittest.main()
