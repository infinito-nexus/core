"""Which root password a deploy tries after an earlier one broke off during a rotation."""

import copy
import secrets
import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles" / "svc-dcs-etcd" / "tasks"
CONTAINER = (
    PROJECT_ROOT
    / "roles/svc-db-mariadb/tests/integration/python/files/fixtures/succeeding_stub.sh"
)
READ, AUTH = "02_secrets.yml", "03_auth.yml"


def _included(task):
    """Returns: the task file a task includes, empty when it includes none."""
    include = task.get("ansible.builtin.include_tasks", task.get("include_tasks", ""))
    return include["file"] if isinstance(include, dict) else include


def _without_owner(task):
    """Returns: the task without its owner, which only root may set."""
    task = copy.deepcopy(task)
    for module in ("ansible.builtin.file", "ansible.builtin.copy"):
        for key in ("owner", "group"):
            task.get(module, {}).pop(key, None)
    return task


def _deploy(reconciled):
    """Returns: the tasks of a deploy that read and write the root password, in the order of the role.

    Args:
        reconciled: whether the cluster takes the declared passwords.
    """
    tasks = []
    for task in load_yaml_any(str(TASKS / "00_core.yml")):
        if any(_included(nested) == READ for nested in task.get("block", [])):
            tasks += load_yaml_any(str(TASKS / READ))
        elif _included(task) == AUTH:
            tasks.append(
                {"name": "Reconcile", "ansible.builtin.assert": {"that": reconciled}}
            )
        elif not _included(task):
            tasks.append(task)
    return [_without_owner(task) for task in tasks if "block" not in task]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestRootPasswordFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.runs = 0
        self.old, self.new = secrets.token_hex(8), secrets.token_hex(8)

    def _run(self, password, reconciled):
        """Returns: the password the deploy takes for the one the cluster holds."""
        self.runs += 1
        base = self.base / f"run-{self.runs}"
        base.mkdir()
        read = base / "previous"
        record = {
            "name": "Record the previous password",
            "ansible.builtin.copy": {
                "content": "{{ etcd_previous_root_password }}",
                "dest": str(read),
                "mode": "0600",
            },
        }
        tasks = _deploy(reconciled)
        index = next(i for i, t in enumerate(tasks) if t["name"] == "Reconcile")
        run = play_with_fake_container(
            base,
            CONTAINER,
            [*tasks[:index], record, *tasks[index:]],
            {
                "ETCD_ROOT_PASSWORD": password,
                "ETCD_SECRETS_DIR": str(self.base / "secrets"),
                "MASK_CREDENTIALS_IN_LOGS": True,
                "STACK_HOST": "localhost",
            },
        )
        self.assertEqual(reconciled, run["rc"] == 0, run["output"])
        return read_text(str(read))

    def test_a_broken_off_rotation_keeps_the_password_the_cluster_holds(self):
        self._run(self.old, reconciled=True)
        self._run(self.new, reconciled=False)
        self.assertEqual(self.old, self._run(self.new, reconciled=True))

    def test_a_finished_rotation_leaves_the_new_password(self):
        self._run(self.old, reconciled=True)
        self._run(self.new, reconciled=True)
        self.assertEqual(self.new, self._run(self.new, reconciled=True))


if __name__ == "__main__":
    unittest.main()
