from __future__ import annotations

import grp
import json
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

from tests.utils.local_play import only_roles, run_plays, write_inventory
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name

ROLE = "web-app-wazuh"
STACK = entity_name(ROLE)
FIXTURES = PROJECT_ROOT / "roles" / ROLE / "tests/integration/python/fixtures"
ENTRYPOINT = PROJECT_ROOT / "roles" / ROLE / "files/shell/certs-entrypoint.sh"
HANDLERS = PROJECT_ROOT / "roles/sys-svc-compose/handlers"
HOST, WORKER = "node-1", "node-2"
MANAGER, INDEXER, DASHBOARD = "manager-1", "indexer-1", "dashboard-1"
TEST_ATTACK = {"path": "/?file=/etc/passwd", "seconds": 1, "pause": 1}
CERTIFICATES = {
    f"{MANAGER}-remoted": f"listener|{MANAGER}|DNS:{MANAGER}",
    f"{MANAGER}-apid": f"listener|{MANAGER}|DNS:{MANAGER}",
    INDEXER: f"indexer|{INDEXER}|DNS:{INDEXER}",
    DASHBOARD: f"dashboard|{DASHBOARD}|DNS:{DASHBOARD}",
    "admin": "admin|admin|",
}


@dataclass(frozen=True)
class Outcome:
    """
    Args:
        green: whether the play ended without a failure.
        output: all it printed.
        handlers: the handlers it ran, in order.
        calls: the words of every call of the container program, in order.
    """

    green: bool
    output: str
    handlers: list[str]
    calls: list[list[str]]


def _topics() -> list[str]:
    """
    Returns:
        Every topic a handler of the stack role listens to.
    """
    listened = [
        handler.get("listen", [])
        for path in sorted(HANDLERS.glob("*.yml"))
        for handler in load_yaml_any(str(path))
    ]
    return sorted(
        {
            topic
            for topics in listened
            for topic in ([topics] if isinstance(topics, str) else topics)
        }
    )


def _recorder(topic: str, record: Path) -> dict:
    """
    Args:
        topic: what the handler listens to.
        record: the file it adds the topic to.
    """
    return {
        "name": f"Record {topic}",
        "listen": topic,
        "ansible.builtin.lineinfile": {
            "path": str(record),
            "line": topic,
            "create": True,
            "mode": "0600",
        },
    }


class CertsPlay:
    family = "Debian"

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.instance = self.work / "compose" / STACK
        self.certs = self.instance / "certs"
        for folder in ("bin", "units", "scripts"):
            (self.work / folder).mkdir()
        self.certs.mkdir(parents=True)
        for name in ("group_vars", "roles", "tasks"):
            (self.work / name).symlink_to(PROJECT_ROOT / name)
        for program, source in (
            ("container", "_container.py"),
            ("systemctl", "systemctl.sh"),
            ("chown", "chown.sh"),
        ):
            shutil.copy(FIXTURES / source, self.work / "bin" / program)
            (self.work / "bin" / program).chmod(0o755)
        shutil.copy(ENTRYPOINT, self.instance)
        self.want(CERTIFICATES)
        self.running({})
        self.groups = {ROLE: [HOST]}
        self.few = only_roles(self.work, ROLE)

    def want(self, certificates: dict[str, str]) -> None:
        lines = [f"{name}|{rest}\n" for name, rest in certificates.items()]
        (self.instance / "certs.list").write_text("".join(lines))

    def running(self, stacks: dict[str, list[str]]) -> None:
        (self.work / "stacks.json").write_text(json.dumps(stacks))

    def swarm(self) -> None:
        self.groups = {
            ROLE: [HOST],
            "svc-swarm-node": [HOST, WORKER],
            "svc-swarm-manager": [HOST],
        }

    def restarted(self) -> None:
        (self.certs / "restart-pending").unlink()

    def _variables(self, report: dict[str, object]) -> dict[str, object]:
        services = {
            "manager": {"name": MANAGER, "messages": {"test": TEST_ATTACK}},
            "indexer": {"name": INDEXER, "ports": {"internal": {"http": 9200}}},
            "console": {"name": DASHBOARD},
            "certs_generator": {"report": report},
        }
        return {
            "ansible_become": False,
            "DIR_COMPOSITIONS": f"{self.work}/compose/",
            "DIR_SYSTEM_SERVICE": f"{self.work}/units",
            "DIR_SCRIPTS_SYSTEMCTL": f"{self.work}/scripts",
            "SYS_SERVICE_GROUP_MANIPULATION": [
                f"{{{{ lookup('unit_name', '{ROLE}') }}}}"
            ],
            "run_once_sys_ctl_alm_compose": True,
            "run_once_sys_service": True,
            "system_service_unit_owner": grp.getgrgid(os.getegid()).gr_name,
            "applications": {ROLE: {"services": services}},
        }

    def play(self, step: str, **report: object) -> Outcome:
        """
        Args:
            step: the task file below ``tasks/certs`` that runs.
            report: what differs from the settings of the daily report.
        """
        records = Path(tempfile.mkdtemp(dir=self.work))
        fired, calls = records / "fired", records / "calls"
        fired.write_text("")
        calls.write_text("")
        write_inventory(self.work, self.groups, {HOST: {}, WORKER: {}})
        issue = {"name": ROLE, "tasks_from": f"certs/{step}.yml"}
        facts = dict.fromkeys(("os_family", "distribution"), self.family)
        play = {
            "hosts": HOST,
            "gather_facts": False,
            "handlers": [_recorder(topic, fired) for topic in _topics()],
            "tasks": [
                {"ansible.builtin.set_fact": {**facts, "cacheable": True}},
                {"applications_carrier": {}},
                {"ansible.builtin.include_role": issue},
            ],
        }
        green, output = run_plays(
            self.work,
            [play],
            self._variables(report),
            FAKE_CALLS=str(fired),
            FAKE_CONTAINER_CALLS=str(calls),
            FAKE_STACK=str(self.work / "stacks.json"),
            PATH=f"{self.work / 'bin'}:{os.environ['PATH']}",
            **self.few,
        )
        return Outcome(
            green,
            output,
            read_text(str(fired)).split(),
            [json.loads(line) for line in read_text(str(calls)).splitlines()],
        )

    def handlers_after(self, step: str, **report: object) -> list[str]:
        """
        Args:
            step: the task file below ``tasks/certs`` that runs.
            report: what differs from the settings of the daily report.

        Returns:
            The handlers the play ran, in order.
        """
        outcome = self.play(step, **report)
        self.assertTrue(outcome.green, outcome.output)
        return outcome.handlers
