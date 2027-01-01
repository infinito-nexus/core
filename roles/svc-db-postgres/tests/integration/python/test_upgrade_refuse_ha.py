from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml

from . import PROJECT_ROOT

PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "volume_container.sh"
ROLE = "svc-db-postgres"
HOSTS = ("mgr-01", "mgr-02", "mgr-03")
FOUNDER_VOLUME = "postgres_data"
SECOND_VOLUME = "postgres_data_mgr-02"
PINNED = 19
REFUSAL = f"PostgreSQL {PINNED} is pinned, but the volumes of"


def _cluster(volume: Path, major: int) -> None:
    """Args:
    volume: the mountpoint the cluster goes to.
    major: the PostgreSQL major that wrote it.
    """
    pgdata = volume / str(major) / "docker"
    (pgdata / "global").mkdir(parents=True)
    (pgdata / "base").mkdir()
    (pgdata / "PG_VERSION").write_text(f"{major}\n", encoding="utf-8")
    (pgdata / "global" / "pg_control").write_text("", encoding="utf-8")


def _deploy(tasks_from: str, volumes: dict[str, int]) -> dict:
    """Run one task file of the role on a three host HA inventory.

    Args:
        tasks_from: the task file, relative to the role's tasks.
        volumes: the major the cluster in each existing volume has.

    Returns:
        ``rc``, the combined ``output`` and the ``calls`` the container
        stand-in got, one line each.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "bin").mkdir()
        shutil.copy(FIXTURE, root / "bin" / "container")
        (root / "bin" / "container").chmod(0o755)
        (root / "volumes").mkdir()
        for name, major in volumes.items():
            _cluster(root / "volumes" / name, major)
        (root / "tasks").symlink_to(PROJECT_ROOT / "tasks")
        members = {host: {"ansible_connection": "local"} for host in HOSTS}
        dump_yaml(
            root / "inventory.yml",
            {
                "all": {
                    "children": {
                        ROLE: {"hosts": members},
                        "svc-swarm-node": {"hosts": {host: {} for host in HOSTS}},
                    }
                }
            },
        )
        dump_yaml(
            root / "play.yml",
            [
                {
                    "hosts": ROLE,
                    "gather_facts": False,
                    "tasks": [
                        {
                            "ansible.builtin.include_role": {
                                "name": ROLE,
                                "tasks_from": tasks_from,
                                "apply": {"run_once": True},
                            }
                        }
                    ],
                }
            ],
        )
        extra = {
            "DEPLOYMENT_MODE": "swarm",
            "IS_COMPOSE_MODE": False,
            "IS_SWARM_MODE": True,
            "STACK_HOST": HOSTS[0],
            "POSTGRES_VERSION_MAJOR": str(PINNED),
            "run_once_sys_svc_container": True,
            "ansible_become": False,
            "ansible_python_interpreter": sys.executable,
        }
        env = {
            **os.environ,
            "PATH": f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}",
            "STUB_ROOT": str(root),
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_HOME": str(root / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(root / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(root / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
        }
        result = subprocess.run(
            [
                str(PLAYBOOK),
                "-i",
                str(root / "inventory.yml"),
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
        calls = root / "calls"
        return {
            "rc": result.returncode,
            "output": result.stdout + result.stderr,
            "calls": read_text(str(calls)).splitlines() if calls.is_file() else [],
        }


def _touching(run: dict) -> list[str]:
    """Args:
        run: one result of ``_deploy``.

    Returns:
        The calls that did more than look at a volume.
    """
    return [call for call in run["calls"] if not call.startswith("volume inspect")]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestPostgresUpgradeRefuseHa(unittest.TestCase):
    def test_the_deploy_stops_before_a_new_major_touches_a_member(self) -> None:
        run = _deploy("00_core.yml", {FOUNDER_VOLUME: PINNED - 1})
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn(REFUSAL, " ".join(run["output"].split()))
        self.assertEqual([], _touching(run))

    def test_an_older_member_besides_the_founder_is_named(self) -> None:
        run = _deploy(
            "upgrade/refuse_ha.yml",
            {FOUNDER_VOLUME: PINNED, SECOND_VOLUME: PINNED - 1},
        )
        self.assertNotEqual(0, run["rc"], run["output"])
        self.assertIn(
            f"{REFUSAL} postgres-mgr-02 hold", " ".join(run["output"].split())
        )

    def test_members_on_the_pinned_major_pass(self) -> None:
        run = _deploy(
            "upgrade/refuse_ha.yml",
            {FOUNDER_VOLUME: PINNED, SECOND_VOLUME: PINNED},
        )
        self.assertEqual(0, run["rc"], run["output"])
        self.assertEqual(len(HOSTS), len(run["calls"]))

    def test_the_first_start_without_any_volume_passes(self) -> None:
        run = _deploy("upgrade/refuse_ha.yml", {})
        self.assertEqual(0, run["rc"], run["output"])


if __name__ == "__main__":
    unittest.main()
