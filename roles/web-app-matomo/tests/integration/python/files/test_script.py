# covers: group_vars/all/** plugins/** roles/sys-service/** roles/sys-timer/** tests/utils/role/play.py
from __future__ import annotations

import getpass
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

from tests.utils.role.play import play_with_fake_container
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

APP = "web-app-matomo"
ROLE = PROJECT_ROOT / "roles" / APP
PROGRAM = ROLE / "files" / "php" / "visit_retention.php"
FIXTURES = Path(__file__).parent / "fixtures" / "retention"
CONTAINER = FIXTURES / "container.sh"
SCHEDULE = load_yaml(PROJECT_ROOT / "group_vars" / "all" / "07_schedule.yml")
TRACKING = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["matomo"]["tracking"]
DAYS = TRACKING["retention_days"] - 13
SITE = "https://matomo.example.org"
OWNER = "33:33"
TIMER_HOSTS = ["manager-1", "worker-1"]
NOTICE = "Matomo will delete every single visit that is older than {} days."
OVERRULED = "while the privacy page names"
ANSWER = {
    "changed": True,
    "days": DAYS,
    "every": 1,
    "pending": True,
    "refused": False,
}


def _play(base: Path, tasks_from: str, extra: dict[str, Any]) -> dict[str, Any]:
    """Args:
        base: the folder of the run.
        tasks_from: the tasks of the role to play.
        extra: further variables.

    Returns:
        What ``play_with_fake_container`` returns, for an inventory that sets
        another number of days than the role.
    """
    (base / "roles").symlink_to(PROJECT_ROOT / "roles")
    return play_with_fake_container(
        base,
        CONTAINER,
        [
            {
                "ansible.builtin.include_vars": {
                    "dir": str(PROJECT_ROOT / "group_vars" / "all"),
                    "extensions": ["yml"],
                    "ignore_unknown_extensions": True,
                }
            },
            {
                "ansible.builtin.file": {
                    "src": str(FIXTURES / "systemctl.sh"),
                    "dest": str(base / "bin" / "systemctl"),
                    "state": "link",
                }
            },
            {"include_role": {"name": APP, "tasks_from": tasks_from}},
        ],
        {
            "applications": {
                APP: {"services": {"matomo": {"tracking": {"retention_days": DAYS}}}}
            },
            "ansible_become": False,
            "application_id": APP,
            "MATOMO_SITE_URL": SITE,
            "MATOMO_RUNTIME_OWNER": OWNER,
            **extra,
        },
    )


def _unit(base: Path) -> dict[str, list[str]]:
    """Args:
        base: the folder of the run.

    Returns:
        Each key of the service unit with its values.
    """
    (path,) = (base / "units").glob("*.service")
    unit: dict[str, list[str]] = {}
    for line in read_text(str(path)).splitlines():
        key, separator, value = line.partition("=")
        if separator:
            unit.setdefault(key, []).append(value)
    return unit


class _Run:
    """One run of the unit the role installed, against a stand-in for the container command."""

    def __init__(
        self,
        base: Path,
        *,
        running: str = "",
        service: str = "",
        resolver: tuple[int, str] = (0, ""),
        code: int = 0,
    ) -> None:
        """Args:
        base: the folder of the play that installed the unit.
        running: name of the compose container that runs.
        service: stack and service key of the swarm service that runs.
        resolver: exit code of the resolver, and the nodes the swarm service runs on,
            separated by blanks.
        code: exit code of the program in the container.
        """
        unit = _unit(base)
        resolved, nodes = resolver
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "answer").write_text("[CHANGED] done\n", encoding="utf-8")
            (root / "exit").write_text(str(code), encoding="utf-8")
            command = unit["ExecStart"][0].replace(
                "/opt/scripts/systemctl", str(base / "scripts")
            )
            done = subprocess.run(
                shlex.split(command),
                env={
                    **dict(value.split("=", 1) for value in unit["Environment"]),
                    "PATH": f"{base / 'bin'}{os.pathsep}{os.environ['PATH']}",
                    "STUB_ROOT": str(root),
                    "STUB_RUNNING": running,
                    "STUB_SERVICE": service,
                    "STUB_RESOLVED": str(resolved),
                    "STUB_NODES": nodes,
                },
                capture_output=True,
                text=True,
                check=False,
            )
            self.code = done.returncode
            self.said = done.stdout + done.stderr
            self.seen = {
                path.name: read_text(str(path))
                for path in root.iterdir()
                if path.name not in {"answer", "exit"}
            }


class _Installed:
    MODE: ClassVar[str]

    @classmethod
    def setUpClass(cls) -> None:
        scratch = tempfile.TemporaryDirectory()
        cls.addClassCleanup(scratch.cleanup)
        cls.base = Path(scratch.name)
        (cls.base / "units").mkdir()
        cls.play = _play(
            cls.base,
            "11_retention.yml",
            {
                "DEPLOYMENT_MODE": cls.MODE,
                "BIN_RESOLVE_CONTAINER_ID": str(FIXTURES / "resolver.sh"),
                "MATOMO_TIMER_HOSTS": TIMER_HOSTS,
                "DIR_SCRIPTS_SYSTEMCTL": str(cls.base / "scripts"),
                "DIR_SYSTEM_SERVICE": f"{cls.base / 'units'}/",
                "system_service_unit_owner": getpass.getuser(),
                "run_once_sys_ctl_alm_compose": True,
                "run_once_sys_lock": True,
                "run_once_sys_service": True,
            },
        )

    def _assert_reports_made(self, run: _Run, address: str) -> None:
        self.assertEqual(run.code, 0, run.said)
        self.assertEqual(run.seen["address"], address)
        self.assertEqual(run.seen["user"], OWNER)
        self.assertEqual(run.seen["command"], "php")
        self.assertEqual(run.seen["program"], read_text(str(PROGRAM)))
        environment = dict(
            line.split("=", 1) for line in run.seen["environment"].splitlines()
        )
        self.assertEqual(
            environment,
            {
                "MATOMO_CONSOLE": "/var/www/html/console",
                "MATOMO_SITE_URL": SITE,
                "MATOMO_VISIT_DAYS": str(DAYS),
                "MATOMO_RETENTION_MODE": "reports",
            },
        )

    def test_the_timer_starts_the_unit_once_a_day(self) -> None:
        self.assertEqual(self.play["rc"], 0, self.play["output"])
        (service,) = (self.base / "units").glob("*.service")
        timer = read_text(str(service.with_suffix(".timer"))).splitlines()
        self.assertIn(
            f"OnCalendar={SCHEDULE['SYS_SCHEDULE_MAINTANANCE_MATOMO_REPORTS']}", timer
        )

    def test_a_failed_run_raises_the_alarm(self) -> None:
        self.assertIn("alm-compose", _unit(self.base)["OnFailure"][0])


class TestComposeTimer(_Installed, unittest.TestCase):
    MODE = "compose"

    def test_the_unit_hands_the_program_to_the_running_container(self) -> None:
        self._assert_reports_made(_Run(self.base, running="matomo"), "matomo")

    def test_a_failing_program_fails_the_unit(self) -> None:
        self.assertEqual(_Run(self.base, running="matomo", code=1).code, 1)

    def test_a_stopped_matomo_is_skipped_with_a_warning(self) -> None:
        run = _Run(self.base, running="matomo-bootstrap")
        self.assertEqual((run.code, run.seen), (0, {}), run.said)
        self.assertIn("warning", run.said)


class TestSwarmTimer(_Installed, unittest.TestCase):
    MODE = "swarm"

    def test_the_unit_hands_the_program_to_the_task_of_this_node(self) -> None:
        self._assert_reports_made(
            _Run(self.base, service="matomo matomo"), "0123456789ab"
        )

    def test_a_failing_program_fails_the_unit(self) -> None:
        self.assertEqual(_Run(self.base, service="matomo matomo", code=1).code, 1)

    def test_a_worker_without_a_task_is_skipped(self) -> None:
        run = _Run(self.base, service="matomo matomo", resolver=(64, ""))
        self.assertEqual((run.code, run.seen), (0, {}), run.said)

    def test_a_manager_skips_while_a_node_with_the_timer_runs_matomo(self) -> None:
        for nodes in ("worker-1", "worker-2 worker-1"):
            with self.subTest(nodes=nodes):
                run = _Run(self.base, service="matomo matomo", resolver=(66, nodes))
                self.assertEqual((run.code, run.seen), (0, {}), run.said)

    def test_a_manager_fails_when_matomo_runs_only_where_no_timer_is(self) -> None:
        for nodes in ("worker-2", "worker-11 worker-2"):
            with self.subTest(nodes=nodes):
                run = _Run(self.base, service="matomo matomo", resolver=(66, nodes))
                self.assertEqual((run.code, run.seen), (67, {}), run.said)
                self.assertIn(f"runs on {nodes.replace(' ', ',')}", run.said)

    def test_a_broken_resolver_fails_the_unit(self) -> None:
        run = _Run(self.base, service="matomo matomo", resolver=(2, ""))
        self.assertEqual((run.code, run.seen), (2, {}), run.said)


class TestProgram(unittest.TestCase):
    @unittest.skipUnless(
        shutil.which("php"), "the program runs in php, as in the image of Matomo"
    )
    def test_php_fed_the_program_refuses_an_empty_environment(self) -> None:
        done = subprocess.run(
            [str(shutil.which("php"))],
            input=read_text(str(PROGRAM)),
            env={},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual((done.returncode, done.stdout), (1, ""), done.stderr)
        self.assertIn("[FAIL] MATOMO_CONSOLE is empty\n", done.stderr)


class TestDeploy(unittest.TestCase):
    def _deploy(self, state: str = "installed", **said: object) -> tuple[dict, dict]:
        """Args:
            state: what the role found: ``installed`` or ``fresh``.
            said: what the program in the container says beside its usual answer.

        Returns:
            The result of the play and what the container received.
        """
        with tempfile.TemporaryDirectory() as scratch:
            base = Path(scratch)
            (base / "answer").write_text(
                json.dumps({**ANSWER, **said}) + "\n", encoding="utf-8"
            )
            (base / "exit").write_text("0", encoding="utf-8")
            play = _play(
                base,
                "utils/visit_days.yml",
                {
                    "MATOMO_HOST_NODE": "localhost",
                    "MATOMO_LOCAL_CID": "cid-of-this-host",
                    "matomo_install_state": {"stdout": state},
                },
            )
            self.assertEqual(play["rc"], 0, play["output"])
            names = ("address", "user", "program", "environment")
            return play, {name: read_text(str(base / name)) for name in names}

    def test_an_update_says_that_old_visits_will_be_deleted(self) -> None:
        play, seen = self._deploy()
        self.assertIn(NOTICE.format(DAYS), play["output"])
        self.assertNotIn(OVERRULED, play["output"])
        self.assertEqual((seen["address"], seen["user"]), ("cid-of-this-host", OWNER))
        self.assertEqual(seen["program"], read_text(str(PROGRAM)))
        environment = seen["environment"].splitlines()
        self.assertIn(f"MATOMO_VISIT_DAYS={DAYS}", environment)
        self.assertIn("MATOMO_RETENTION_MODE=days", environment)

    def test_a_fresh_installation_has_no_visits_to_warn_about(self) -> None:
        play, _ = self._deploy("fresh")
        self.assertNotIn("Matomo will delete", play["output"])

    def test_a_server_that_deletes_already_is_not_warned_again(self) -> None:
        play, _ = self._deploy(pending=False)
        self.assertNotIn("Matomo will delete", play["output"])
        self.assertNotIn(OVERRULED, play["output"])

    def test_a_deletion_that_runs_less_than_daily_is_named(self) -> None:
        play, _ = self._deploy(every=30)
        self.assertIn(OVERRULED, play["output"])
        self.assertIn(f"after {DAYS} days, once in 30 days", play["output"])

    def test_a_number_an_administrator_saved_is_named(self) -> None:
        play, _ = self._deploy(days=365)
        self.assertIn(NOTICE.format(365), play["output"])
        self.assertIn(OVERRULED, play["output"])
        self.assertIn(f"names {DAYS} days", play["output"])

    def test_a_deletion_an_administrator_switched_off_is_named(self) -> None:
        play, _ = self._deploy(pending=False, refused=True)
        self.assertNotIn("Matomo will delete", play["output"])
        self.assertIn("Matomo deletes no visit", play["output"])


class TestBothStepsBelongToTheDeploy(unittest.TestCase):
    def _reached(self, name: str) -> set[str]:
        """Args:
            name: a tasks file of the role.

        Returns:
            This file and every tasks file of the role it includes.
        """
        reached = {name}
        queue = list(load_yaml_any(str(ROLE / "tasks" / name), default_if_missing=[]))
        while queue:
            task = queue.pop()
            queue += task.get("block", [])
            include = task.get("include_tasks") or task.get("import_tasks")
            file = include.get("file") if isinstance(include, dict) else include
            if file and "{{" not in file:
                reached |= self._reached(file)
        return reached

    def test_the_role_installs_the_timer_and_writes_the_number(self) -> None:
        self.assertLessEqual(
            {"11_retention.yml", "utils/visit_days.yml"}, self._reached("main.yml")
        )


if __name__ == "__main__":
    unittest.main()
