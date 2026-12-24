"""Play the relay's own ``tasks/enable.yml`` against a host whose port 25 docker
holds. Every task that would change the host is replaced by a log line, so the
log shows what the deploy had touched before it stopped.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import ClassVar

from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, load_yaml_any

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "sys-svc-mail-smtp"
START = "🚀 Ensure the local relay is listening"
CHANGES_THE_HOST = {
    "include_role",
    "package_install",
    "ansible.builtin.template",
    "ansible.builtin.command",
    "ansible.builtin.systemd",
}

RECORD = 'printf "%s\\n" "$@" > "$(dirname "$0")'
ASKED = {
    "ss": ["-Htlnpu"],
    "container": [
        "ps",
        "--filter",
        "publish=25",
        "--format",
        (
            '{{.Names}}\t{{.Label "com.docker.compose.project.working_dir"}}\t'
            '{{.Label "com.docker.stack.namespace"}}'
        ),
    ],
}

STALWART = "stalwart\t/opt/compose/stalwart\t\n"
HOSTS = {
    "test-round": ('0.0.0.0:25 0.0.0.0:* users:(("dockerd",pid=7,fd=4))', STALWART),
    "swarm-node": ('*:25 *:* users:(("dockerd",pid=7,fd=4))', ""),
    "public-address": (
        '198.51.100.7:25 0.0.0.0:* users:(("dockerd",pid=7,fd=4))',
        STALWART,
    ),
    "running-relay": ('127.0.0.1:25 0.0.0.0:* users:(("master",pid=812,fd=13))', ""),
    "free-port": ('0.0.0.0:22 0.0.0.0:* users:(("sshd",pid=9,fd=3))', ""),
    "no-docker": (None, None),
}

_RECAP = re.compile(
    r"^(?P<host>\S+)\s*:\s*ok=\d+\s+changed=\d+\s+"
    r"unreachable=\d+\s+failed=(?P<failed>\d+)",
    re.MULTILINE,
)
_FAILURE = re.compile(r"^fatal: \[(?P<host>[^\]]+)\].*\n(?:[ ].*\n|\n)*", re.MULTILINE)


def _script(path: Path, body: str) -> None:
    path.write_text(f"#!/bin/sh\n{body}\n")
    path.chmod(0o755)


def _recorded(task: dict) -> dict:
    """The task itself, or a log line in place of one that changes the host."""
    if CHANGES_THE_HOST.isdisjoint(task):
        return task
    return {
        "name": task["name"],
        "ansible.builtin.lineinfile": {
            "path": "{{ host_dir }}/touched",
            "line": task["name"],
            "create": True,
        },
    }


def _run(work: Path) -> tuple[str, dict[str, int], dict[str, str]]:
    """Play the role once on every host of :data:`HOSTS`.

    Args:
        work: an empty directory for the play, the fakes and their state.

    Returns:
        The play output, the failed count and the failure text per host.
    """
    role = work / "roles" / "sys-svc-mail-smtp"
    shutil.copytree(ROLE, role, ignore=shutil.ignore_patterns("tests", "__pycache__"))
    tasks = load_yaml_any(str(ROLE / "tasks" / "enable.yml"))
    dump_yaml(
        role / "tasks" / "enable.yml",
        [_recorded(t) for t in tasks if "once/flag" not in str(t)],
    )
    hosts = {}
    for host, (listener, publishers) in HOSTS.items():
        directory = work / host
        directory.mkdir()
        hosts[host] = {
            "ansible_connection": "local",
            "ansible_python_interpreter": sys.executable,
            "host_dir": str(directory),
            "BIN_COMPOSE": "/usr/local/bin/compose",
            "BIN_CONTAINER": str(directory / "container"),
        }
        if listener is not None:
            _script(
                directory / "ss",
                f"{RECORD}/ss.asked\"\ncat <<'END'\ntcp LISTEN 0 4096 {listener}\nEND",
            )
            _script(
                directory / "container",
                f"{RECORD}/container.asked\"\nprintf '%s' '{publishers}'",
            )
    inventory = work / "inventory.yml"
    dump_yaml(inventory, {"all": {"hosts": hosts}})
    playbook = work / "play.yml"
    dump_yaml(
        playbook,
        [
            {
                "hosts": "all",
                "gather_facts": False,
                "environment": {"PATH": "{{ host_dir }}:/usr/bin:/bin"},
                "tasks": [
                    {
                        "include_role": {
                            "name": "sys-svc-mail-smtp",
                            "tasks_from": "enable.yml",
                        }
                    }
                ],
            }
        ],
    )
    env = dict(os.environ)
    env.update(
        {
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_ROLES_PATH": str(work / "roles"),
            "ANSIBLE_LOCAL_TEMP": str(work / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(work / "ansible-remote"),
            "ANSIBLE_NOCOLOR": "1",
        }
    )
    result = subprocess.run(
        ["ansible-playbook", "-i", str(inventory), str(playbook)],
        cwd=str(PROJECT_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    failed = {m["host"]: int(m["failed"]) for m in _RECAP.finditer(result.stdout)}
    failures = {m["host"]: m.group(0) for m in _FAILURE.finditer(result.stdout)}
    return result.stdout + result.stderr, failed, failures


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestTheRelayPortGuard(unittest.TestCase):
    output: ClassVar[str] = ""
    failed: ClassVar[dict[str, int]] = {}
    failures: ClassVar[dict[str, str]] = {}
    touched: ClassVar[dict[str, list[str]]] = {}
    asked: ClassVar[dict[str, list[str]]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        with tempfile.TemporaryDirectory(prefix="relay-port-") as tmp:
            work = Path(tmp)
            cls.output, cls.failed, cls.failures = _run(work)
            for host in HOSTS:
                log = work / host / "touched"
                cls.touched[host] = (
                    read_text(str(log)).splitlines() if log.exists() else []
                )
            for program in ASKED:
                asked = work / "test-round" / f"{program}.asked"
                if asked.exists():
                    cls.asked[program] = read_text(str(asked)).splitlines()

    def test_the_guard_asks_for_processes_and_for_the_containers_on_the_port(self):
        self.assertEqual(self.asked, ASKED, self.output)

    def test_a_mail_server_on_the_loopback_stops_the_deploy_before_any_change(self):
        for host in ("test-round", "swarm-node"):
            with self.subTest(host=host):
                self.assertEqual(self.failed.get(host), 1, self.output)
                self.assertEqual(self.touched[host], [])

    def test_the_stop_names_the_container_and_a_command_that_keeps_the_mail(self):
        failure = self.failures.get("test-round", "")
        self.assertIn(
            "The port belongs to container stalwart. Stop it with: "
            "/usr/local/bin/compose --chdir /opt/compose/stalwart down\n",
            failure,
            self.output,
        )

    def test_the_stop_names_the_swarm_service_behind_the_routing_mesh(self):
        failure = self.failures.get("swarm-node", "")
        self.assertIn("docker stack rm <stack>\n", failure, self.output)

    def test_a_host_whose_loopback_port_is_free_gets_its_relay(self):
        for host in ("public-address", "running-relay", "free-port", "no-docker"):
            with self.subTest(host=host):
                self.assertEqual(self.failed.get(host), 0, self.output)
                self.assertEqual(self.touched[host][-1:], [START])


if __name__ == "__main__":
    unittest.main()
