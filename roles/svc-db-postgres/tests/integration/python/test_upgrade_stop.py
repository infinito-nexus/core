from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

STOP = PROJECT_ROOT / "roles" / "svc-db-postgres" / "tasks" / "upgrade" / "stop.yml"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
SERVICE = "postgres_postgres"
STACK_NODE = "manager-1"
FAKE = """\
#!{python}
import json
import sys
from pathlib import Path

base = Path(__file__).resolve().parent.parent
scenario = (base / "scenario").read_text().strip()
args = sys.argv[1:]
with (base / "calls").open("a") as calls:
    calls.write(json.dumps(args) + "\\n")
if args[:2] == ["service", "ps"]:
    if scenario == "missing":
        sys.stderr.write("Error: No such service: " + args[2] + "\\n")
        sys.exit(1)
    print("{node}" if scenario == "here" else "worker-2")
elif args[:1] == ["ps"]:
    polls = base / "polls"
    count = int(polls.read_text()) if polls.exists() else 0
    polls.write_text(str(count + 1))
    if scenario == "here" and count == 0:
        print("0123456789ab")
"""


def _run(root: Path, scenario: str, mode: str) -> dict:
    """Args:
        root: the directory holding ``play.yml``.
        scenario: ``here`` (the service runs on the stack host), ``away`` (it
            runs on another node) or ``missing`` (no such service).
        mode: ``compose`` or ``swarm``.

    Returns:
        ``rc``, the combined ``output`` and the ``calls`` the fake container
        CLI answered, each as its argv list.
    """
    base = root / f"{mode}-{scenario}"
    (base / "bin").mkdir(parents=True)
    (base / "scenario").write_text(scenario, encoding="utf-8")
    fake = base / "bin" / "container"
    fake.write_text(
        FAKE.replace("{python}", sys.executable).replace("{node}", STACK_NODE),
        encoding="utf-8",
    )
    fake.chmod(0o755)
    extra = {
        "IS_COMPOSE_MODE": mode == "compose",
        "IS_SWARM_MODE": mode == "swarm",
        "STACK_HOST": "localhost",
        "STACK_HOST_NODE": STACK_NODE,
        "POSTGRES_SERVICE": SERVICE,
        "POSTGRES_CONTAINER": "postgres",
        "POSTGRES_VOLUME": "postgres_data",
        "POSTGRES_VERSION_MAJOR": "19",
        "POSTGRES_UPGRADE_STOP_SECONDS": 600,
        "postgres_cluster": {"major": 18, "source_path": "/volume/18/docker"},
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
    calls = base / "calls"
    return {
        "rc": result.returncode,
        "output": result.stdout + result.stderr,
        "calls": (
            [json.loads(line) for line in read_text(str(calls)).splitlines()]
            if calls.is_file()
            else []
        ),
    }


def _verbs(run: dict) -> list[list[str]]:
    """Args:
        run: one result of ``_run``.

    Returns:
        The leading words of every call, ``service`` calls with their verb.
    """
    return [call[:2] if call[0] == "service" else call[:1] for call in run["calls"]]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestPostgresUpgradeStop(unittest.TestCase):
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
                        "tasks": [{"ansible.builtin.include_tasks": str(STOP)}],
                    }
                ],
            )
            cls.runs = {
                "compose": _run(root, "here", "compose"),
                "here": _run(root, "here", "swarm"),
                "away": _run(root, "away", "swarm"),
                "missing": _run(root, "missing", "swarm"),
            }

    def test_compose_stops_and_removes_the_container(self) -> None:
        run = self.runs["compose"]
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual(
            [["stop", "--time", "600", "postgres"], ["rm", "postgres"]], run["calls"]
        )

    def test_swarm_scales_the_service_to_zero_and_waits_until_its_container_is_gone(
        self,
    ) -> None:
        run = self.runs["here"]
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual(
            [["service", "ps"], ["service", "scale"], ["ps"], ["ps"]], _verbs(run)
        )
        self.assertIn(f"{SERVICE}=0", run["calls"][1])

    def test_swarm_leaves_a_service_on_another_node_running(self) -> None:
        run = self.runs["away"]
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertEqual([["service", "ps"]], _verbs(run))
        self.assertIn("worker-2", run["output"])

    def test_swarm_without_the_service_only_confirms_no_container_runs(self) -> None:
        run = self.runs["missing"]
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual([["service", "ps"], ["ps"]], _verbs(run))


if __name__ == "__main__":
    unittest.main()
