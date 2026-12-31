# covers: tasks/stages/03_destructor.yml playbook.yml utils/roles/applications/wazuh/agents.py
from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from tests.utils.local_play import by_group, run_plays, write_inventory
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.applications.wazuh.agents import watched_hosts
from utils.roles.invocations import (
    deploy_closure,
    included_roles,
    iter_tasks,
    stage_files,
)
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.validation.invokable import types_from_group_names

from . import PROJECT_ROOT
from ._play import APPLICATION, ROLE, now

PAUSE, TESTS = "sys-svc-app-control", "test-e2e-cli"
LATE = "TEST_E2E_CLI_LATE"
STAGE = stage_files(PROJECT_ROOT, [])[-1]
ASKED_FOR = load_yaml_any(
    str(PROJECT_ROOT / "roles" / TESTS / ROLE_FILE_META_SERVICES)
)[TESTS]["required_by"]
SWITCH, RUNTIME = ASKED_FOR["switch"], ASKED_FOR["runtimes"][0]
HOSTS = {
    "manager": [APPLICATION, "svc-db-openldap"],
    "app-server": ["web-app-matomo"],
    "swarm-worker": ["svc-swarm-node", "svc-swarm-worker"],
    "storage": ["svc-storage-nfs-server"],
    "workstation": ["dsk-code"],
    "mesh-workstation": ["dsk-code", "svc-net-wireguard"],
    "served-workstation": ["dsk-code", "web-app-matomo"],
}
WATCHED = set(HOSTS) - {"workstation", "mesh-workstation"}
PLAY = load_yaml_any(str(PROJECT_ROOT / "playbook.yml"))[0]
DEBIAN = {"os_family": "Debian", "distribution": "Debian"}


def _stage_roles() -> list[tuple[str, dict]]:
    """
    Returns:
        Every role the last stage includes by name, in the order it does, with
        its task.
    """
    return [
        (role, task)
        for task in iter_tasks(load_yaml_any(str(STAGE)))
        for role in included_roles(task, frozenset({ROLE, PAUSE, TESTS}), globs=False)[
            0
        ]
    ]


class TestTheAgentReachesEveryHost(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.lost: list[str] = []
        self.variables: dict[str, object] = {}
        (self.work / "group_vars").symlink_to(PROJECT_ROOT / "group_vars")
        cannot_join = {
            "ansible.builtin.fail": {"msg": "this host cannot join"},
            "when": "inventory_hostname in lost",
        }
        for step in ("main", "check"):
            self._stand_in(ROLE, step, "{{ inventory_hostname }}", cannot_join)
        self.own = [
            step
            for step in load_yaml_any(str(STAGE))
            if any(
                ROLE in included_roles(task, frozenset({ROLE}), globs=False)[0]
                for task in iter_tasks([step])
            )
        ]

    def _stand_in(self, role: str, step: str, line: str, *more: dict) -> None:
        """
        Args:
            role: the role that is replaced.
            step: the task file of the role that is replaced.
            line: what the file writes into a record of the same name.
            more: the tasks behind it.
        """
        dump_yaml(
            self.work / "roles" / role / "tasks" / f"{step}.yml",
            [
                {
                    "ansible.builtin.lineinfile": {
                        "path": f"{self.work}/{step}",
                        "line": line,
                        "create": True,
                        "mode": "0600",
                    },
                    "throttle": 1,
                },
                *more,
            ],
        )

    def _ended_red(
        self, hosts: dict[str, list[str]], whitelist: str, steps: list[dict]
    ) -> list[str]:
        """
        Args:
            hosts: the groups of every host of the inventory.
            whitelist: the applications the deploy is limited to, comma-separated;
                empty for a whole deploy.
            steps: what the stages of the deploy do.

        Returns:
            The hosts that end as failed, in the order of the recap.
        """
        write_inventory(self.work, by_group(hosts), {host: {} for host in hosts})
        play = {
            "hosts": "all",
            "gather_facts": False,
            "any_errors_fatal": PLAY["any_errors_fatal"],
            "tasks": [{**PLAY["tasks"][0], "block": steps}],
        }
        green, output = run_plays(
            self.work,
            [play],
            {
                "APPLICATIONS_WHITELIST": whitelist,
                "lost": self.lost,
                **self.variables,
            },
        )
        red = re.findall(r"^(\S+) +: .*\bfailed=[1-9]", output, re.MULTILINE)
        self.assertEqual(not red, green, output)
        return red

    def _reached(
        self, hosts: dict[str, list[str]], whitelist: str
    ) -> dict[str, set[str]]:
        """
        Args:
            hosts: the groups of every host of the inventory.
            whitelist: the applications the deploy is limited to, comma-separated;
                empty for a whole deploy.

        Returns:
            The hosts that join their manager and those that are checked.
        """
        self.assertEqual(self.lost, self._ended_red(hosts, whitelist, self.own))
        reached = {}
        for step in ("main", "check"):
            record = self.work / step
            reached[step] = set(now(record).split()) if record.exists() else set()
            record.unlink(missing_ok=True)
        return reached

    def test_a_deploy_joins_and_checks_every_host_but_the_workstations(self) -> None:
        self.assertEqual({"main": WATCHED, "check": WATCHED}, self._reached(HOSTS, ""))

    def test_a_whitelist_run_with_wazuh_joins_and_checks_them_too(self) -> None:
        self.assertEqual(
            {"main": WATCHED, "check": WATCHED},
            self._reached(HOSTS, f"web-app-matomo,{APPLICATION}"),
        )

    def test_a_whitelist_run_without_wazuh_still_checks_them(self) -> None:
        self.assertEqual(
            {"main": set(), "check": WATCHED}, self._reached(HOSTS, "web-app-matomo")
        )

    def test_an_inventory_without_wazuh_neither_joins_nor_checks(self) -> None:
        hosts = {name: groups for name, groups in HOSTS.items() if name != "manager"}
        self.assertEqual({"main": set(), "check": set()}, self._reached(hosts, ""))

    def test_only_the_host_of_the_manager_is_prepared_for_its_port_and_domain(
        self,
    ) -> None:
        for host, groups in HOSTS.items():
            with self.subTest(host=host):
                roles = deploy_closure(
                    {},
                    groups,
                    project_root=PROJECT_ROOT,
                    host_types=types_from_group_names(groups),
                    group_names=groups,
                )
                self.assertEqual(APPLICATION in groups, APPLICATION in roles)

    def test_a_host_that_cannot_join_keeps_no_other_from_it(self) -> None:
        self.lost = ["storage"]
        self.assertEqual(
            {"main": WATCHED, "check": WATCHED - {"storage"}}, self._reached(HOSTS, "")
        )

    def test_a_failure_outside_the_step_of_the_agent_ends_every_host(self) -> None:
        broken = {
            "ansible.builtin.fail": {"msg": "this host broke"},
            "when": "inventory_hostname == 'storage'",
        }
        for place, steps in {
            "before": [broken, *self.own],
            "after": [*self.own, broken],
        }.items():
            with self.subTest(place=place):
                self.assertEqual(
                    sorted(HOSTS), sorted(self._ended_red(HOSTS, "", steps))
                )

    def test_both_passes_of_the_cli_tests_follow_the_switch_of_the_deploy(self) -> None:
        self._stand_in(TESTS, "main", f"{{{{ {LATE} | default(false) }}}}")
        steps = [task for role, task in _stage_roles() if role == TESTS]
        for wanted, passes in {True: ["False", "True"], False: []}.items():
            with self.subTest(wanted=wanted):
                self.variables = {"RUNTIME": RUNTIME, SWITCH: wanted}
                self.assertEqual([], self._ended_red({"manager": []}, "", steps))
                record = self.work / "main"
                self.assertEqual(passes, now(record).split() if record.exists() else [])
                record.unlink(missing_ok=True)

    def test_the_deploy_test_expects_an_agent_on_the_same_hosts(self) -> None:
        hostvars = {
            host: {"group_names": groups, "ansible_facts": DEBIAN}
            for host, groups in HOSTS.items()
        }
        self.assertEqual(sorted(WATCHED), watched_hosts(HOSTS, hostvars, PROJECT_ROOT))

    def test_the_agent_joins_after_the_pause_state_and_before_the_late_tests(
        self,
    ) -> None:
        self._stand_in(PAUSE, "main", "pause state")
        self._stand_in(TESTS, "main", f"tests {{{{ {LATE} | default(false) }}}}")
        unjoined = {
            "ansible.builtin.fail": {"msg": "checked before it joined"},
            "when": f"inventory_hostname not in lookup('file', '{self.work}/main')",
        }
        told = {
            "ansible.builtin.lineinfile": {
                "path": f"{self.work}/main",
                "line": "{{ inventory_hostname }} is checked",
            }
        }
        self._stand_in(ROLE, "check", "{{ inventory_hostname }}", unjoined, told)
        self.variables = {
            "RUNTIME": RUNTIME,
            SWITCH: True,
            "IS_STACK_HOST": True,
            "run_once_sys_svc_compose": True,
        }
        steps = [task for _role, task in _stage_roles()]
        self.assertEqual([], self._ended_red({"manager": [APPLICATION]}, "", steps))
        self.assertEqual(
            [
                "tests False",
                "pause state",
                "manager",
                "manager is checked",
                "tests True",
            ],
            now(self.work / "main").splitlines(),
        )


if __name__ == "__main__":
    unittest.main()
