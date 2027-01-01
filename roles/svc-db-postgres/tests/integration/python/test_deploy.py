# covers: roles/svc-db-postgres/tasks/** roles/svc-db-postgres/filter_plugins/postgres_kubernetes.py utils/roles/db/cloudnativepg/**
from __future__ import annotations

import copy
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

from tests.integration.infrastructure.kubernetes._engine import server
from tests.integration.infrastructure.kubernetes.test_postgres_cluster import (
    ENGINE,
    ROLE,
    _rendered,
    _tasks,
    _value,
)
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml
from utils.kubernetes.status import RESTARTED
from utils.roles.db.cloudnativepg.engine import SETTINGS_MARK

TASKS = PROJECT_ROOT / "roles" / ROLE / "tasks"
KUBECTL = (
    PROJECT_ROOT
    / "roles/sys-svc-compose/tests/integration/python/fixtures/servers/kubectl.sh"
)
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
HERE = {"ansible_connection": "local", "ansible_python_interpreter": sys.executable}
BY_HAND = "2026-12-29T02:00:00Z"
OLDER = "registry.invalid/postgres:older"
FACTS = {"postgres_images", "postgres_waiting"}


def _steps(folder: Path) -> list[dict[str, Any]]:
    """
    Args:
        folder: where the programs of the play and the answers of the cluster are.

    Returns:
        The steps of the deploy from the first look at the engine to its apply.
        The operator takes the time in which the cluster changes, and the apply
        shows what it would hand over.
    """
    found = []
    for task in _tasks("06_kubernetes.yml"):
        include = task.get("include_tasks")
        if isinstance(include, dict):
            file = str(TASKS / include["file"])
            found.append({**task, "include_tasks": {**include, "file": file}})
        elif "include_role" in task:
            change = {"cmd": "mv later.json servers.json", "chdir": str(folder)}
            found.append({"ansible.builtin.command": change})
        elif FACTS & {*task.get("ansible.builtin.set_fact", {})}:
            found.append(task)
        elif "kubernetes_engine" in task:
            shown = {"msg": task["kubernetes_engine"]["manifests"]}
            kept = {word: task[word] for word in ("loop", "loop_control")}
            found.append({"ansible.builtin.debug": shown, **kept})
    return found


def _servers(lost: str) -> list[dict[str, Any]]:
    """
    Args:
        lost: the names of the servers that do not answer, one letter each.

    Returns:
        Three servers, as the cluster lists them.
    """
    found = [server(name, "9.99") for name in "abc"]
    for item in found:
        if item["metadata"]["name"] in lost:
            item["status"]["conditions"][0]["status"] = "Unknown"
    return found


class TestDeploy(unittest.TestCase):
    def _deploy(self, *answers: dict[str, Any], lost: str = "") -> str:
        settings = json.loads(_value("{{ POSTGRES_CLUSTER_SETTINGS | to_json }}"))
        with tempfile.TemporaryDirectory() as name:
            folder = Path(name)
            program = folder / "kubectl"
            program.write_text(read_text(str(KUBECTL)))
            program.chmod(0o755)
            for file, answer in zip(("servers", "later"), answers, strict=True):
                (folder / f"{file}.json").write_text(json.dumps({"items": [answer]}))
            dump_yaml(folder / "hosts.yml", {"all": {"hosts": {"one": HERE}}})
            content = {
                "hosts": "one",
                "gather_facts": False,
                "vars": {
                    "STACK_HOST": "one",
                    "application_id": ROLE,
                    "POSTGRES_CLUSTER": json.loads(
                        _value("{{ POSTGRES_CLUSTER | to_json }}")
                    ),
                    "POSTGRES_CLUSTER_KIND": "Cluster",
                    "POSTGRES_CLUSTER_SETTINGS": settings,
                    "postgres_cluster_servers": _servers(lost),
                },
                "tasks": _steps(folder),
            }
            dump_yaml(folder / "play.yml", [content])
            filters = PROJECT_ROOT / "roles" / ROLE / "filter_plugins"
            done = subprocess.run(
                [
                    str(PLAYBOOK),
                    "-i",
                    str(folder / "hosts.yml"),
                    str(folder / "play.yml"),
                ],
                cwd=str(PROJECT_ROOT),
                env={
                    **os.environ,
                    "PATH": f"{folder}{os.pathsep}{os.environ['PATH']}",
                    "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                    "ANSIBLE_FILTER_PLUGINS": str(filters),
                    "ANSIBLE_HOME": str(folder / "home"),
                    "ANSIBLE_NOCOLOR": "1",
                },
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        return done.stdout

    def test_a_restart_by_hand_during_the_deploy_stays(self) -> None:
        before = {**_rendered(ENGINE)["Cluster", "postgres"], "status": {}}
        later = copy.deepcopy(before)
        later["metadata"]["annotations"][RESTARTED] = BY_HAND
        self.assertIn(BY_HAND, self._deploy(before, later))
        self.assertNotIn(BY_HAND, self._deploy(before, before))

    def test_a_new_image_comes_after_the_settings_whatever_the_operator_does(
        self,
    ) -> None:
        before = copy.deepcopy(_rendered(ENGINE)["Cluster", "postgres"])
        before["spec"]["imageName"] = OLDER
        later = {**before, "status": {"phase": "Upgrading cluster"}}
        before["status"] = {"phase": "Cluster in healthy state"}
        self.assertIn(f"(item={OLDER})", self._deploy(before, later))

    def test_a_new_image_with_new_settings_waits_for_a_lost_server(self) -> None:
        before = copy.deepcopy(_rendered(ENGINE)["Cluster", "postgres"])
        newer = before["spec"]["imageName"]
        before["spec"]["imageName"] = OLDER
        before["metadata"]["annotations"][SETTINGS_MARK] = "older"
        whole = before["spec"]["instances"]
        before["status"] = {
            "phase": "Cluster in healthy state",
            "readyInstances": whole,
        }
        short = {**before, "status": {"readyInstances": whole - 1}}

        def images(shown: str) -> set[str]:
            return {*re.findall(r"imageName\W+([\w./:-]+)", shown)}

        self.assertEqual({OLDER, newer}, images(self._deploy(before, before)))
        self.assertEqual({OLDER}, images(self._deploy(short, short, lost="c")))


if __name__ == "__main__":
    unittest.main()
