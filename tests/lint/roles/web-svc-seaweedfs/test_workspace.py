import json
import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

TASKS = PROJECT_ROOT / "roles" / "web-svc-seaweedfs" / "tasks"
WORKSPACE_PLAYBOOK = PROJECT_ROOT / "playbook-workspace.yml"
EXPANDED = ("utils/workspace/", "utils/s3_config/")


def _tasks(relative):
    return load_yaml_any(str(TASKS / relative))


def _flat(tasks):
    for task in tasks:
        yield task
        for section in ("block", "always", "rescue"):
            yield from _flat(task.get(section, []))
        include = str(task.get("include_tasks", ""))
        if include.startswith(EXPANDED):
            yield from _flat(_tasks(include))


def _index(tasks, prefix):
    names = [task.get("name", "") for task in tasks]
    found = [i for i, name in enumerate(names) if name.startswith(prefix)]
    if len(found) != 1:
        raise AssertionError(f"expected one task starting {prefix!r}, got {found}")
    return found[0]


class TestWorkspaceApply(unittest.TestCase):
    def setUp(self):
        self.apply = list(_flat(_tasks("utils/workspace/apply.yml")))

    def test_the_slot_check_runs_before_anything_is_written(self):
        slot = _index(self.apply, "🧮 Refuse the workspace")
        for later in (
            "💾 Write the record",
            "🔐 Hand the keys to OpenBao",
            "📁 Create the state bucket",
            "📄 Assemble s3.json",
        ):
            with self.subTest(task=later):
                self.assertLess(slot, _index(self.apply, later))


class TestWorkspaceDestroy(unittest.TestCase):
    def setUp(self):
        self.destroy = list(_flat(_tasks("utils/workspace/destroy.yml")))

    def test_destroy_refuses_before_it_removes_anything(self):
        refuse = _index(self.destroy, "🛑 Refuse while the workspace bucket")
        for later in ("🧹 Remove the record", "🗑 Delete the workspace bucket"):
            with self.subTest(task=later):
                self.assertLess(refuse, _index(self.destroy, later))

    def test_destroy_ends_access_before_it_deletes_the_bucket(self):
        order = [
            _index(self.destroy, prefix)
            for prefix in (
                "🧹 Remove the record",
                "📄 Assemble s3.json",
                "📣 Reload the S3 identities",
                "⏳ Wait until the removed keys are refused",
                "🗑 Delete the workspace bucket",
            )
        ]
        self.assertEqual(order, sorted(order))

    def test_the_count_is_read_before_anything_is_removed(self):
        handed = _index(self.destroy, "📤 Hand the state files")
        self.assertLess(_index(self.destroy, "🔍 List the objects"), handed)
        for later in ("🧹 Remove the record", "🗑 Delete the workspace bucket"):
            with self.subTest(task=later):
                self.assertLess(handed, _index(self.destroy, later))

    def test_openbao_destroys_after_this_role(self):
        (play,) = load_yaml_any(str(WORKSPACE_PLAYBOOK))
        order = list(reversed(play["vars"]["workspace_roles"]))
        self.assertLess(
            order.index("web-svc-seaweedfs"), order.index("web-app-openbao")
        )


class TestWorkspaceSecrets(unittest.TestCase):
    FILES = (
        "utils/workspace/apply.yml",
        "utils/workspace/destroy.yml",
    )
    KEYED = (
        "access_key",
        "secret_key",
        "seaweedfs_ws_record",
        "_seaweedfs_openbao_login",
        "CREDENTIALS",
    )

    def _all(self):
        for relative in self.FILES:
            for task in _flat(_tasks(relative)):
                yield relative, task

    def test_every_task_that_handles_keys_is_masked(self):
        for relative, task in self._all():
            handles = (
                any(
                    needle in json.dumps(task.get("args", {}))
                    or needle in json.dumps(task.get("ansible.builtin.set_fact", {}))
                    or needle in json.dumps(task.get("ansible.builtin.copy", {}))
                    for needle in self.KEYED
                )
                or "ansible.builtin.slurp" in task
            )
            if not handles:
                continue
            with self.subTest(file=relative, task=task.get("name")):
                self.assertEqual(
                    task.get("no_log"), "{{ MASK_CREDENTIALS_IN_LOGS | bool }}"
                )


if __name__ == "__main__":
    unittest.main()
