# covers: roles/web-svc-cdn/tasks/00_core.yml roles/web-svc-cdn/tasks/02_retire.yml roles/web-svc-cdn/vars/main.yml
from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles" / "web-svc-cdn"
RETIRE = "02_retire.yml"
FAKE = Path(__file__).parent / "fixtures" / "calls.sh"
CHANGED = re.compile(r"^(\S+)\s*:\s*ok=\d+\s+changed=(\d+)", re.MULTILINE)
KEPT = {
    "still-internal": {"CDN_FLAVOR": "internal"},
    "no-stack-host": {"IS_STACK_HOST": False},
    "kubernetes": {"IS_COMPOSE_MODE": False, "IS_KUBERNETES_MODE": True},
}
RETIRED = {
    "compose": {},
    "half-removed": {},
    "swarm": {"IS_COMPOSE_MODE": False, "IS_SWARM_MODE": True},
}


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestRetire(unittest.TestCase):
    def setUp(self) -> None:
        self.work = Path(tempfile.mkdtemp(prefix="cdn-retire-"))
        self.addCleanup(shutil.rmtree, self.work, ignore_errors=True)
        self.calls = self.work / "calls"
        self.calls.touch()
        self.bin = self.work / "bin"
        self.bin.mkdir()
        for name in ("compose", "container"):
            (self.bin / name).symlink_to(FAKE)
        hosts = {}
        for name, values in {**KEPT, **RETIRED, "never-had-one": {}}.items():
            hosts[name] = {
                "ansible_connection": "local",
                "ansible_python_interpreter": sys.executable,
                "BIN_COMPOSE": str(self.bin / "compose"),
                "CDN_FLAVOR": "external",
                "DIR_COMPOSITIONS": f"{self.work / name}/",
                "IS_COMPOSE_MODE": True,
                "IS_KUBERNETES_MODE": False,
                "IS_STACK_HOST": True,
                "IS_SWARM_MODE": False,
                **values,
            }
        for name in (*KEPT, *RETIRED):
            for app in ("cdn", "neighbour"):
                (self.work / name / app / "volumes").mkdir(parents=True)
                (self.work / name / app / "compose.yml").touch()
        (self.work / "half-removed" / "cdn" / "compose.yml").unlink()
        dump_yaml(self.work / "inventory.yml", {"all": {"hosts": hosts}})
        core = load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))
        (retire,) = (
            {**task, "when": [block["when"], task["when"]]}
            for block in core
            for task in block.get("block", ())
            if task.get("include_tasks") == RETIRE
        )
        values = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
        play = {
            "hosts": "all",
            "gather_facts": False,
            "vars": {"CDN_INSTANCE": values["CDN_INSTANCE"]},
            "tasks": [{**retire, "include_tasks": str(ROLE / "tasks" / RETIRE)}],
        }
        dump_yaml(self.work / "playbook.yml", [play])

    def deploy(self) -> dict[str, int]:
        """
        Returns:
            How many tasks changed something, by host.
        """
        done = subprocess.run(
            [
                "ansible-playbook",
                "-i",
                str(self.work / "inventory.yml"),
                str(self.work / "playbook.yml"),
            ],
            cwd=str(PROJECT_ROOT),
            env={
                **os.environ,
                "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
                "ANSIBLE_LOCAL_TEMP": str(self.work / "ansible-local"),
                "ANSIBLE_REMOTE_TEMP": str(self.work / "ansible-remote"),
                "ANSIBLE_NOCOLOR": "1",
                "FAKE_CALLS": str(self.calls),
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        return {name: int(count) for name, count in CHANGED.findall(done.stdout)}

    def called(self) -> list[str]:
        return sorted(
            self.calls.read_text().splitlines()  # nocheck: cache-read  own file
        )

    def test_only_a_left_over_stack_goes_and_a_second_deploy_changes_nothing(self):
        first = self.deploy()
        left = {
            name for name in (*KEPT, *RETIRED) if (self.work / name / "cdn").exists()
        }
        self.assertEqual(set(KEPT), left)
        for name in (*KEPT, *RETIRED):
            self.assertTrue((self.work / name / "neighbour" / "compose.yml").exists())
        self.assertEqual(set(RETIRED), {name for name, count in first.items() if count})
        once = [
            f"compose --chdir {self.work}/compose/cdn/ down --remove-orphans",
            "container stack rm cdn",
        ]
        self.assertEqual(once, self.called())
        self.assertEqual({0}, set(self.deploy().values()))
        self.assertEqual(once, self.called())


if __name__ == "__main__":
    unittest.main()
