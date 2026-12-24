import io
import os
import re
import stat
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

SCRIPT = PROJECT_ROOT / "roles/web-app-mattermost/files/shell/install.sh"
STUBS = Path(__file__).parent / "fixtures"
RELEASE = "mattermost-team-11.11.0-linux-arm64.tar.gz"
PLUGINS = ("mattermost-plugin-calls-v1.9.0", "mattermost-plugin-boards-v9.1.2")
PLUGIN_FILES = [
    f"{plugin}-linux-arm64.tar.gz{suffix}"
    for plugin in PLUGINS
    for suffix in ("", ".sig")
]
MAKEFILE = "".join(
    f"PLUGIN_PACKAGES {sign} {plugin}\n"
    for sign, plugin in zip((":=", "+=", "+="), ("$(NONE)", *PLUGINS), strict=True)
)


class TestInstall(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / "image"
        self.app = self.root / "mattermost"
        self.server = Path(tmp.name) / "server"
        self.bin = Path(tmp.name) / "bin"
        for path in (self.root, self.server, self.bin):
            path.mkdir()
        (self.bin / "curl").symlink_to(STUBS / "curl.sh")
        for name in ("dpkg", "groupadd", "useradd", "chown"):
            (self.bin / name).symlink_to(STUBS / "record.sh")
        self.log = Path(tmp.name) / "calls.log"
        self.log.touch()
        text = read_text(str(SCRIPT))
        self.assertIn("tar -xz -C /\n", text)
        text = text.replace("tar -xz -C /\n", f"tar -xz -C {self.root}\n")
        self.script = re.sub(r"(?<=[ =])/mattermost\b", str(self.app), text)

    def offer(self, *packed, **files):
        with tarfile.open(self.server / RELEASE, "w:gz") as release:
            for name in ("bin/mattermost", *packed):
                entry = tarfile.TarInfo(f"mattermost/{name}")
                entry.size = 4
                release.addfile(entry, io.BytesIO(b"data"))
        for name, content in files.items():
            (self.server / name).write_text(content)

    def install(self):
        return subprocess.run(
            ["bash", "-c", self.script, "install", "11.11.0", "mm", "2000", "2001"],
            env={
                **os.environ,
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "STUB_SERVER": str(self.server),
                "STUB_LOG": str(self.log),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def plugins(self):
        return sorted(
            path.name for path in (self.app / "prepackaged_plugins").iterdir()
        )

    def test_plugins_the_release_brings_are_kept_and_the_runtime_user_owns_it_all(self):
        self.offer("prepackaged_plugins/calls.tar.gz")
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.plugins(), ["calls.tar.gz"])
        calls = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        self.assertEqual(calls[-1], f"chown -R 2000:2001 {self.app}")
        secrets = self.app / ".postgresql"
        self.assertEqual(stat.S_IMODE(secrets.stat().st_mode), 0o700)

    def test_a_release_without_plugins_gets_each_listed_one_with_its_signature(self):
        self.offer(Makefile=MAKEFILE, **dict.fromkeys(PLUGIN_FILES, "plugin"))
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.plugins(), sorted(PLUGIN_FILES))

    def test_a_missing_download_fails_the_build(self):
        everything = {"Makefile": MAKEFILE, **dict.fromkeys(PLUGIN_FILES, "plugin")}
        for missing in (RELEASE, "Makefile", PLUGIN_FILES[1]):
            with self.subTest(missing=missing):
                self.offer(**everything)
                (self.server / missing).unlink()
                self.assertNotEqual(self.install().returncode, 0)
                calls = self.log.read_text()  # nocheck: cache-read tempdir
                self.assertNotIn("chown", calls)

    def test_a_makefile_that_lists_no_plugin_fails_the_build(self):
        self.offer(Makefile="PLUGIN_PACKAGES = $(shell ./plugins.sh)\n")
        self.assertNotEqual(self.install().returncode, 0)


if __name__ == "__main__":
    unittest.main()
