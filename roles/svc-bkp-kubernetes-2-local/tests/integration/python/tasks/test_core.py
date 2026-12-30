# covers: ansible.cfg group_vars/all/07_schedule.yml roles/svc-bkp-kubernetes-2-local/tasks/** roles/svc-bkp-kubernetes-2-local/vars/main.yml roles/svc-bkp-kubernetes-2-local/meta/** roles/svc-bkp-kubernetes-2-local/lookup_plugins/** utils/kubernetes/**

from __future__ import annotations

import hashlib
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from datetime import time, timedelta
from pathlib import Path
from typing import Any

from utils.cache.applications import get_variants
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.kubernetes.backup.settings import App, load
from utils.modes import KUBERNETES, MODES
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN
from utils.roles.meta_lookup import get_role_mode_enabled

ROLE = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
WRONG_HOST = "🧭 Refuse a host that cannot save the cluster"
LOST_TOGETHER = "🧭 Refuse a backup that is lost together with the cluster"
META = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["kubernetes-2-local"]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestTasks(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.folder = Path(scratch.name)

    def written(self, name: str, content: Any) -> str:
        path = self.folder / name
        dump_yaml(path, content)
        return str(path)

    def environment(self) -> dict[str, str]:
        lookups = (PROJECT_ROOT / "plugins" / "lookup", ROLE / "lookup_plugins")
        return {
            **os.environ,
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_LOOKUP_PLUGINS": os.pathsep.join(map(str, lookups)),
            "ANSIBLE_HOME": str(self.folder / "home"),
            "ANSIBLE_NOCOLOR": "1",
        }

    def play(
        self,
        name: str,
        tasks: list[dict[str, Any]],
        groups: dict[str, list[str]],
        **variables: Any,
    ) -> tuple[int, str]:
        """
        Args:
            name: the name of the play, one word.
            tasks: tasks of the role.
            groups: the hosts of each group of the inventory.
            variables: what the inventory and the deploy set.

        Returns:
            The exit code of the play and its output on one line.
        """
        given = {
            "ansible_python_interpreter": sys.executable,
            "ansible_become": False,
            "DIR_SCRIPTS_SYSTEMCTL": str(self.folder / "scripts"),
            "BKP_KUBERNETES_2_LOCAL": META,
            **variables,
        }
        play = {
            "hosts": "localhost",
            "connection": "local",
            "gather_facts": False,
            "vars_files": [str(ROLE / ROLE_FILE_VARS_MAIN)],
            "tasks": tasks,
        }
        children = {
            group: {"hosts": {host: {} for host in hosts}}
            for group, hosts in groups.items()
        }
        devices = {"all": {"hosts": {"localhost": {}}, "children": children}}
        done = subprocess.run(
            [
                str(PLAYBOOK),
                "-i",
                self.written(f"{name}-devices.yml", devices),
                "-e",
                f"@{self.written(f'{name}-given.yml', given)}",
                self.written(f"{name}.yml", [play]),
            ],
            cwd=str(PROJECT_ROOT),
            env=self.environment(),
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, " ".join((done.stdout + done.stderr).split())

    def refused(
        self, name: str, groups: dict[str, list[str]] | None = None, **variables: Any
    ) -> tuple[bool, str]:
        """
        Args:
            name: the task that refuses.
            groups: the hosts of each group of the inventory.
            variables: what the inventory sets.
        """
        tasks = load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))
        chosen = [task for task in tasks if task.get("name") == name]
        self.assertEqual(len(chosen), 1)
        code, said = self.play("refusal", chosen, groups or {}, **variables)
        return code != 0, said

    def test_only_the_host_that_deploys_the_cluster_saves_it(self) -> None:
        for is_kubernetes, is_stack_host in ((True, False), (False, True)):
            with self.subTest(kubernetes=is_kubernetes, stack_host=is_stack_host):
                is_refused, said = self.refused(
                    WRONG_HOST,
                    IS_KUBERNETES_MODE=is_kubernetes,
                    IS_STACK_HOST=is_stack_host,
                    STACK_HOST="server-1",
                )
                self.assertTrue(is_refused, said)
                self.assertIn("Put server-1 into its group", said)
        is_refused, said = self.refused(
            WRONG_HOST,
            IS_KUBERNETES_MODE=True,
            IS_STACK_HOST=True,
            STACK_HOST="server-1",
        )
        self.assertFalse(is_refused, said)

    def test_a_copy_has_to_leave_the_cluster(self) -> None:
        own = {"svc-k3s-member": ["server-1", "server-2"]}
        for groups, stack_host, elsewhere, expected in (
            (own, "server-1", False, True),
            ({**own, "svc-bkp-remote-2-local": ["server-2"]}, "server-1", False, True),
            ({**own, "svc-bkp-remote-2-local": ["vault"]}, "server-1", False, False),
            (own, "server-1", True, False),
            ({}, "deploy-host", False, False),
        ):
            with self.subTest(groups=groups, elsewhere=elsewhere):
                is_refused, said = self.refused(
                    LOST_TOGETHER,
                    groups,
                    BKP_KUBERNETES_2_LOCAL={**META, "fetched_elsewhere": elsewhere},
                    STACK_HOST=stack_host,
                )
                self.assertEqual(is_refused, expected, said)

    def test_the_role_names_the_modes_it_accepts(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                is_refused, said = self.refused(
                    WRONG_HOST,
                    IS_KUBERNETES_MODE=mode == KUBERNETES,
                    IS_STACK_HOST=True,
                    STACK_HOST="server-1",
                )
                is_named = get_role_mode_enabled(ROLE, mode=mode)
                self.assertEqual(is_named, not is_refused, said)

    def test_the_lab_accepts_what_the_ci_deploys(self) -> None:
        nodes = ["server-1", "server-2", "server-3"]
        for index, variant in enumerate(get_variants()[ROLE.name]):
            with self.subTest(variant=index):
                is_refused, said = self.refused(
                    LOST_TOGETHER,
                    {"svc-k3s-member": nodes},
                    BKP_KUBERNETES_2_LOCAL=variant["services"]["kubernetes-2-local"],
                    STACK_HOST=nodes[0],
                )
                self.assertFalse(is_refused, said)

    def test_the_backup_waits_for_no_long_copy_and_holds_up_none(self) -> None:
        schedule = load_yaml_any(str(PROJECT_ROOT / "group_vars/all/07_schedule.yml"))
        secrets, cluster, device = (
            timedelta(hours=start.hour, minutes=start.minute)
            for start in (
                time.fromisoformat(schedule[name].removeprefix("*-*-* "))
                for name in (
                    "SYS_SCHEDULE_BACKUP_SECRETS_TO_LOCAL",
                    "SYS_SCHEDULE_BACKUP_KUBERNETES_TO_LOCAL",
                    "SYS_SCHEDULE_BACKUP_LOCAL_TO_DEVICE",
                )
            )
        )
        delay = timedelta(minutes=int(schedule["RANDOMIZED_DELAY_SEC"].rstrip("min")))
        self.assertGreater(cluster, secrets + delay)
        self.assertGreater(device, cluster + delay)

    def test_only_a_backup_of_this_machine_is_one_from_before(self) -> None:
        tasks = load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))
        first = next(task["vars"] for task in tasks if "vars" in task)
        asking = [task for task in tasks if "register" in task]
        with Path("/etc/machine-id").open("rb") as own:
            machine = hashlib.file_digest(own, "sha256").hexdigest()
        for owner, is_first in (("0" * 64, True), (machine, False)):
            with self.subTest(is_first=is_first):
                backups = self.folder / "backups"
                generation = "backup-kubernetes-to-local/20270101010000"
                (backups / owner / generation).mkdir(parents=True)
                judging = {
                    "ansible.builtin.assert": {
                        "that": "(is_first_backup | bool) == is_expected"
                    },
                    "vars": {
                        "is_first_backup": first["is_first_backup"],
                        "is_expected": is_first,
                    },
                }
                code, said = self.play(
                    "before", [*asking, judging], {}, DIR_BACKUPS=str(backups)
                )
                self.assertEqual(code, 0, said)

    def test_the_program_reads_what_the_deploy_writes(self) -> None:
        tasks = load_yaml_any(str(ROLE / "tasks" / "01_program.yml"))
        writing = tasks[-1]
        app = {
            "left_out": ["cache"],
            "unsaved": [],
            "running": [],
            "databases": [],
        }
        writing["vars"]["bkp_kubernetes_2_local_settings"]["apps"] = {"demo": app}
        (self.folder / "scripts" / "svc-bkp-kubernetes-2-local").mkdir(parents=True)
        for access, kubectl in (
            ({}, (META["kubectl"],)),
            (
                {"kubeconfig": "/etc/a.yaml"},
                (META["kubectl"], "--kubeconfig=/etc/a.yaml"),
            ),
        ):
            with self.subTest(access=access):
                code, said = self.play(
                    "settings",
                    [writing],
                    {},
                    KUBERNETES_ACCESS=access,
                    KUBERNETES_BUSYBOX_IMAGE="busybox:1",
                    DIR_BACKUPS="/backups",
                )
                self.assertEqual(code, 0, said)
                (path,) = self.folder.glob("scripts/*/settings.json")
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                settings = load(path)
                self.assertEqual(settings.kubectl, kubectl)
                self.assertEqual(settings.start_seconds, META["start_seconds"])
                self.assertEqual(settings.reserve_percent, META["reserve_percent"])
                self.assertEqual(settings.pod_resources, META["pod_resources"])
                self.assertEqual(
                    settings.apps, (App("demo", left_out=frozenset({"cache"})),)
                )


if __name__ == "__main__":
    unittest.main()
