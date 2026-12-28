from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

CERTS = PROJECT_ROOT / "roles" / "web-app-wazuh" / "tasks" / "certs" / "swarm.yml"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
TOOL_VERSION = "5.0.0"
TOPOLOGY = "nodes: {}\n"
CURRENT = hashlib.sha256(TOPOLOGY.encode()).hexdigest()
FAKE = """\
#!{python}
import json
import sys
from pathlib import Path

base = Path(__file__).resolve().parent.parent
running = base / "running"
args = sys.argv[1:]
with (base / "calls").open("a") as calls:
    calls.write(json.dumps(args) + "\\n")
if args[:2] == ["service", "ls"] and running.exists():
    print("0123456789ab")
elif args[:2] == ["stack", "rm"]:
    running.unlink()
    (base / "stopping").touch()
elif args[:2] == ["ps", "--quiet"] and (base / "stopping").exists():
    (base / "stopping").unlink()
    print("0123456789ab")
elif args[0] == "run":
    (base / "certs" / "root-ca.pem").write_text("new")
"""


def _run(root: Path, name: str, *, running: bool, marker: str) -> dict:
    """Args:
        root: the directory holding ``play.yml``.
        name: the directory of this run below ``root``.
        running: whether the stack has services when the deploy starts.
        marker: the content of ``certs.complete``, empty for no marker.

    Returns:
        ``rc``, the combined ``output``, the ``verbs`` of every call of the fake
        container CLI, and the ``cert``, ``marker`` and ``copies`` the run left.
    """
    base = root / name
    (base / "bin").mkdir(parents=True)
    (base / "certs").mkdir()
    (base / "certs" / "root-ca.pem").write_text("old", encoding="utf-8")
    (base / "certs.yml").write_text(TOPOLOGY, encoding="utf-8")
    if running:
        (base / "running").touch()
    if marker:
        (base / "certs.complete").write_text(f"{marker}\n", encoding="utf-8")
    fake = base / "bin" / "container"
    fake.write_text(FAKE.replace("{python}", sys.executable), encoding="utf-8")
    fake.chmod(0o755)
    extra = {
        "application_id": "web-app-wazuh",
        "WAZUH_CERTS_MARKER_HOST": str(base / "certs.complete"),
        "WAZUH_CERTS_CONFIG_HOST": str(base / "certs.yml"),
        "WAZUH_CERTS_DIR_HOST": str(base / "certs"),
        "WAZUH_CERTS_REQUIRED_FILES": [str(base / "certs" / "root-ca.pem")],
        "WAZUH_CERTS_TOOL_VERSION": TOOL_VERSION,
        "WAZUH_CERTS_TOOL_URL": "https://packages.example/certs-tool.sh",
        "WAZUH_CERTS_GENERATOR_IMAGE": "wazuh-certs-generator",
        "WAZUH_CERTS_GENERATOR_CONTAINER": "wazuh-certs-generator",
        "WAZUH_CERTS_GENERATOR_MOUNTS": [],
        "WAZUH_CERTS_ENTRYPOINT_TARGET": "/entrypoint.sh",
        "WAZUH_SERVICE_GID": "1000",
        "ansible_become": False,
        "ansible_python_interpreter": sys.executable,
    }
    env = dict(os.environ)
    env.update(
        {
            "PATH": f"{base / 'bin'}{os.pathsep}{env.get('PATH', '')}",
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_HOME": str(base / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(base / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(base / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
        }
    )
    result = subprocess.run(
        [
            str(PLAYBOOK),
            "-i",
            "localhost,",
            str(root / "play.yml"),
            "-e",
            json.dumps(extra),
        ],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    left = base / "certs.complete"
    calls = [json.loads(line) for line in read_text(str(base / "calls")).splitlines()]
    return {
        "rc": result.returncode,
        "output": result.stdout + result.stderr,
        "verbs": [
            " ".join(call[:2])
            if call[0] in ("service", "stack", "network")
            else call[0]
            for call in calls
        ],
        "cert": read_text(str(base / "certs" / "root-ca.pem")),
        "marker": read_text(str(left)).strip() if left.is_file() else "",
        "copies": {
            path.parent.name: read_text(str(path))
            for path in base.glob("certs-*/root-ca.pem")
        },
    }


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestSwarmCertsUpgrade(unittest.TestCase):
    runs: ClassVar[dict] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dump_yaml(
                root / "play.yml",
                [
                    {
                        "hosts": "localhost",
                        "connection": "local",
                        "gather_facts": False,
                        "tasks": [{"ansible.builtin.include_tasks": str(CERTS)}],
                    }
                ],
            )
            cls.runs = {
                "major": _run(root, "major", running=True, marker="0a1b 4.14"),
                "same": _run(root, "same", running=True, marker="0a1b 5.0.0"),
                "unmarked": _run(root, "unmarked", running=True, marker=""),
                "versionless": _run(root, "versionless", running=True, marker="0a1b"),
                "unreadable": _run(root, "unreadable", running=True, marker="0a1b v4"),
                "current": _run(
                    root, "current", running=True, marker=f"{CURRENT} {TOOL_VERSION}"
                ),
            }

    def test_a_major_upgrade_removes_the_old_stack_before_it_issues_certs(self) -> None:
        run = self.runs["major"]
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual(
            ["service ls", "stack rm", "ps", "ps", "network ls", "pull", "ps", "run"],
            run["verbs"],
        )
        self.assertEqual(
            ("new", f"{CURRENT} {TOOL_VERSION}", {"certs-4.14": "old"}),
            (run["cert"], run["marker"], run["copies"]),
        )

    def test_any_other_stale_marker_leaves_the_running_stack_and_its_certs(
        self,
    ) -> None:
        for name in ("same", "unmarked", "versionless", "unreadable"):
            with self.subTest(name):
                run = self.runs[name]
                self.assertNotEqual(0, run["rc"], run["output"])
                self.assertEqual(["service ls"], run["verbs"])
                self.assertEqual("old", run["cert"])

    def test_current_certs_change_nothing(self) -> None:
        run = self.runs["current"]
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual(["service ls"], run["verbs"])
        self.assertEqual("old", run["cert"])


if __name__ == "__main__":
    unittest.main()
