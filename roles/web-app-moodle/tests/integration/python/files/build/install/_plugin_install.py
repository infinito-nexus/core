import os
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import ClassVar

STUBS = Path(__file__).parent / "fixtures"


class PluginInstall:
    """Args:
    SCRIPT: installer under test.
    PREFIX: name of the plugin in its environment variables.
    PARENT: variable that names the folder below which the plugin lies.
    PLUGIN: folder of the plugin below the code of Moodle.
    FOLDER: top folder of the release archive.
    FILES: content of the release archive below that folder.
    """

    ENV: ClassVar[dict] = {}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.plugin = root / "moodle code" / self.PLUGIN
        self.plugin.mkdir(parents=True)
        (self.plugin / "version.php").write_text("former")
        (self.plugin / "dropped.php").write_text("former")
        self.scratch = root / "scratch"
        self.scratch.mkdir()
        self.archive = root / "plugin.zip"
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for name in ("curl", "unzip"):
            (bin_dir / name).symlink_to(STUBS / f"{name}.sh")
        self.env = {
            **os.environ,
            **self.ENV,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(self.scratch),
            "STUB_ARCHIVE": str(self.archive),
            "MOODLE_CODE_DIR": str(root / "moodle code"),
            self.PARENT: str(Path(self.PLUGIN).parent),
            f"MOODLE_{self.PREFIX}_PLUGIN_RELPATH": self.PLUGIN,
            f"MOODLE_{self.PREFIX}_PLUGIN_ARCHIVE_URL": "https://example.org/plugin",
        }

    def pack(self, files, folder):
        with zipfile.ZipFile(self.archive, "w") as archive:
            for name, content in files.items():
                archive.writestr(f"{folder}/{name}", content)

    def install(self):
        return subprocess.run(
            ["bash", str(self.SCRIPT)],
            env=self.env,
            capture_output=True,
            text=True,
            check=False,
        )

    def installed(self):
        content = {}
        for path in self.plugin.rglob("*"):  # nocheck: project-walk tempdir
            if path.is_file():
                text = path.read_text()  # nocheck: cache-read tempdir
                content[path.relative_to(self.plugin).as_posix()] = text
        return content

    def check_replacement(self, expected):
        self.pack(self.FILES, folder=self.FOLDER)
        done = self.install()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.installed(), expected)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def check_failed_download(self):
        former = self.installed()
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(self.installed(), former)

    def check_foreign_archive(self):
        self.pack(self.FILES, folder="moodle-mod_other-1.0")
        self.assertNotEqual(self.install().returncode, 0)
        self.assertNotIn("new", self.installed().values())
