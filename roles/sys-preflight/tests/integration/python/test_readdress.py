from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

READDRESS = PROJECT_ROOT / "roles" / "sys-preflight" / "tasks" / "readdress.yml"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
FAKE = """\
#!{python}
import json
import sys
from pathlib import Path

base = Path(__file__).resolve().parent.parent
args = sys.argv[1:]
if args[0] == "ps":
    project = args[-1].rpartition("=")[2]
    for name in json.loads((base / "projects").read_text()).get(project, []):
        print(name)
else:
    with (base / "calls").open("a") as calls:
        calls.write(json.dumps(args) + "\\n")
"""


def _calls(projects: dict[str, list[str]]) -> list[list[str]]:
    """Args:
        projects: compose project -> its containers on the host.

    Returns:
        Every changing call the fake container CLI answered, as argv lists.
    """
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        (base / "bin").mkdir()
        (base / "projects").write_text(json.dumps(projects), encoding="utf-8")
        fake = base / "bin" / "container"
        fake.write_text(FAKE.replace("{python}", sys.executable), encoding="utf-8")
        fake.chmod(0o755)
        dump_yaml(
            base / "play.yml",
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "tasks": [{"ansible.builtin.include_tasks": str(READDRESS)}],
                }
            ],
        )
        extra = {
            "preflight_network_ownership": {
                "recreatable": [{"name": "wazuh", "owners": ["wazuh", "web-app-wazuh"]}]
            },
            "ansible_become": False,
            "ansible_python_interpreter": sys.executable,
        }
        env = {
            **os.environ,
            "PATH": f"{base / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_HOME": str(base / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(base / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(base / "ansible-remote"),
        }
        result = subprocess.run(
            [
                str(PLAYBOOK),
                "-i",
                "localhost,",
                str(base / "play.yml"),
                "-e",
                json.dumps(extra),
            ],
            cwd=str(PROJECT_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            raise AssertionError(result.stdout + result.stderr)
        return [
            json.loads(line) for line in read_text(str(base / "calls")).splitlines()
        ]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestReaddress(unittest.TestCase):
    def test_every_container_of_the_project_stops_before_the_network_goes(self) -> None:
        projects = {
            "wazuh": ["manager", "exporter"],
            "web-app-wazuh": ["indexer"],
            "gitea": ["gitea"],
        }
        self.assertEqual(
            _calls(projects),
            [
                ["stop", "--time", "600", "manager", "exporter", "indexer"],
                ["rm", "manager", "exporter", "indexer"],
                ["network", "rm", "wazuh"],
            ],
        )

    def test_a_network_without_containers_is_only_removed(self) -> None:
        self.assertEqual(_calls({}), [["network", "rm", "wazuh"]])


if __name__ == "__main__":
    unittest.main()
