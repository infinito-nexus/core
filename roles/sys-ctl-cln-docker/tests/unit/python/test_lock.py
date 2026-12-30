# covers: roles/sys-ctl-cln-docker/tasks/main.yml roles/svc-opt-ssd-hdd/tasks/main.yml
import shlex
import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

CLEANUP = ["apps", "disc-space", "prune"]
UNITS = {
    "BIN_LOCK": "lock",
    "SYS_SERVICE_GROUP_MANIPULATION": [*CLEANUP, "backup", "optimizer", "pull"],
    "SYS_SERVICE_GROUP_CLEANUP": CLEANUP,
    "SYS_SERVICE_CLEANUP_DOCKER": "prune",
    "SYS_SERVICE_OPTIMIZE_DRIVE": "optimizer",
    "SYS_SERVICE_BACKUP_REMOTE_2_LOCAL": "pull",
    "SYS_TIMEOUT_BACKUP_SERVICES": "1h",
    "SYS_TIMEOUT_STORAGE_OPTIMIZER": "20min",
}


def unit_vars(tasks):
    """
    Args:
        tasks: a task list, with or without blocks.

    Returns:
        The variables of its first include of `sys-service`.
    """
    for task in tasks:
        if task.get("include_role", {}).get("name") == "sys-service":
            return task["vars"]
        if found := unit_vars(task.get("block", [])):
            return found
    return None


def waits_for(role):
    """
    Args:
        role: a role that installs a unit with a lock.

    Returns:
        The units that have to end before this unit runs.
    """
    tasks = load_yaml_any(str(PROJECT_ROOT / "roles" / role / ROLE_FILE_TASKS_MAIN))
    env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    env.filters["difference"] = lambda units, others: [
        unit for unit in units if unit not in others
    ]
    command = env.from_string(
        unit_vars(tasks)["system_service_tpl_exec_start_pre"]
    ).render(UNITS)
    arguments = shlex.split(command)
    ignore = arguments.index("--ignore")
    return set(arguments[1:ignore]) - set(arguments[ignore:])


class TestLock(unittest.TestCase):
    def test_the_prune_waits_until_no_unit_keeps_containers_stopped(self):
        self.assertEqual(
            waits_for("sys-ctl-cln-docker"), {"backup", "optimizer", "pull"}
        )

    def test_the_storage_optimizer_waits_for_a_running_prune(self):
        self.assertEqual(waits_for("svc-opt-ssd-hdd"), {"backup", "prune"})


if __name__ == "__main__":
    unittest.main()
