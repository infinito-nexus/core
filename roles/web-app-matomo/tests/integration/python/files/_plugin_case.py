import os
import subprocess
import tempfile
from pathlib import Path

from utils.cache.files import read_text

CONSOLE_STUB = Path(__file__).parent / "fixtures" / "console.sh"
ROOT = "/var/www/html"
PLUGIN = "Design"
INSTALLED_ONLY = f"""[Plugins]
Plugins[] = "{PLUGIN}Extra"

[PluginsInstalled]
PluginsInstalled[] = "{PLUGIN}"
"""


class PluginCase:
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.app = Path(tmp.name) / "html"
        self.target = self.app / "plugins" / PLUGIN
        self.target.parent.mkdir(parents=True)
        (self.app / "config").mkdir()
        (self.app / "config/config.ini.php").write_text(INSTALLED_ONLY)
        (self.app / "console").symlink_to(CONSOLE_STUB)
        self.log = Path(tmp.name) / "calls.log"

    def write(self, folder, files):
        for name, content in files.items():
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def run_script(self, script, *args, stdin, fail):
        """Args: script: path; args: its parameters; stdin: its input; fail: console command that fails."""
        text = read_text(str(script))
        self.assertIn(ROOT, text)
        self.log.write_text("")
        return subprocess.run(
            ["sh", "-c", text.replace(ROOT, str(self.app)), script.name, *args],
            input=stdin,
            env={**os.environ, "STUB_LOG": str(self.log), "STUB_FAIL": fail},
            capture_output=True,
            text=True,
            check=False,
        )

    def calls(self):
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir

    def installed(self):
        content = {}
        for path in self.target.rglob("*"):  # nocheck: project-walk tempdir
            if path.is_file():
                text = path.read_text()  # nocheck: cache-read tempdir
                content[path.relative_to(self.target).as_posix()] = text
        return content
