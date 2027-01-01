import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles/web-app-matomo"
CONTAINER_STUB = Path(__file__).parent / "fixtures" / "container"
CONFIG = """[database]
host = old
username = old
password = old
dbname = old
[General]
trusted_hosts[] = "old"
"""


class TestConfigPatches(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        (self.root / "container").symlink_to(CONTAINER_STUB)
        self.config = self.root / "config.ini.php"
        self.config.write_text(CONFIG)
        self.environment = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        self.environment.filters["quote"] = shlex.quote
        self.environment.globals["lookup"] = lambda _kind, path: read_text(
            str(ROLE / "files" / path)
        )

    def patch(self, tasks: str, stdin: str, **variables: str) -> str:
        """
        Args:
            tasks: file of the patch below the role's tasks.
            stdin: what the task sends to the command.
            variables: environment of the task.

        Returns:
            Output of the patch, its ``container exec`` run by a stand-in.
        """
        shell = load_yaml_any(str(ROLE / "tasks" / tasks))[0]["ansible.builtin.shell"]
        command = self.environment.from_string(shell["cmd"]).render(
            MATOMO_LOCAL_CID="matomo",
            MATOMO_CONFIG=str(self.config),
            MATOMO_FILES_USER="root",
        )
        self.assertTrue(command.startswith("container exec "))
        done = subprocess.run(
            ["sh", "-c", command],
            env={"PATH": f"{self.root}:/usr/bin:/bin", **variables},
            input=stdin,
            capture_output=True,
            text=True,
            check=True,
            timeout=30,
        )
        return done.stdout.strip()

    def content(self) -> str:
        return self.config.read_text()  # nocheck: cache-read - test scratch file

    def test_the_database_patch_runs_in_the_container(self):
        answers = [
            self.patch(
                "05_patch_database.yml",
                "secret\n",
                PATCH_HOST="db",
                PATCH_NAME="matomo",
                PATCH_USERNAME="user",
            )
            for _ in range(2)
        ]
        self.assertEqual(["PATCHED", ""], answers)
        content = self.content()
        self.assertIn(
            "host = db\nusername = user\npassword = secret\ndbname = matomo\n", content
        )

    def test_the_trusted_hosts_patch_runs_in_the_container(self):
        script = read_text(str(ROLE / "files/shell/patch/trusted_hosts.sh"))
        answers = [
            self.patch(
                "06_patch_trusted_hosts.yml",
                script,
                CFG=str(self.config),
                DOMAIN="matomo.example",
                SIBLINGS="matomo.onion",
                SERVICE="matomo",
                LOCAL="127.0.0.1:80",
            )
            for _ in range(2)
        ]
        self.assertEqual(["PATCHED", ""], answers)
        content = self.content()
        for host in ("matomo.example", "matomo.onion", "matomo", "127.0.0.1:80"):
            self.assertIn(f'trusted_hosts[] = "{host}"\n', content)
        self.assertNotIn('"old"', content)
