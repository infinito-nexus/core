# covers: roles/web-app-openbao/** roles/web-app-openbao/tests/unit/*/** utils/** group_vars/** plugins/** library/** templates/** roles/web-svc-seaweedfs/tasks/utils/workspace/destroy.yml
from __future__ import annotations

import shlex
import unittest
from typing import Any

from ansible.plugins.filter.core import to_bool
from jinja2 import Environment, StrictUndefined, UndefinedError, select_autoescape
from jinja2.nativetypes import NativeEnvironment

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openbao"
A = "ws-0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
B = "ws-9f8e7d6c-5b4a-4c3d-8e2f-1a0b9c8d7e6f"


def destroy_tasks() -> list[dict[str, Any]]:
    return load_yaml_any(str(ROLE_DIR / "tasks/workspace/destroy.yml"))


def task_of(tasks: list[dict[str, Any]], register: str) -> dict[str, Any]:
    return next(task for task in tasks if task.get("register") == register)


def apply_task(register: str) -> dict[str, Any]:
    return task_of(load_yaml_any(str(ROLE_DIR / "tasks/workspace/apply.yml")), register)


def apply_task_shell(register: str) -> str:
    return apply_task(register)["ansible.builtin.shell"]


def policy_script(shell: str, **facts: Any) -> tuple[str, list[str]]:
    """
    Args:
        shell: the command of a policy task, rendered for workspace ``A``.
        facts: the loop variables the command reads.

    Returns:
        The policy name its script sets ``p`` to, and the script's statements.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["quote"] = shlex.quote
    rendered = env.from_string(shell).render(
        OPENBAO_LOCAL_CID="openbao", WORKSPACE=A.removeprefix("ws-"), **facts
    )
    statements = [part.strip() for part in shlex.split(rendered)[-1].split(";")]
    (name,) = [part.removeprefix("p=") for part in statements if part.startswith("p=")]
    return name, statements


def guard_passes(**facts: Any) -> bool:
    """Args:
    facts: the facts the guard of ``tasks/workspace/destroy.yml`` sees.

    Returns:
        Whether every condition of the guard holds; an undefined fact fails it
        as Ansible's ``assert`` does.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    try:
        return all(
            env.compile_expression(condition)(**facts)
            for condition in destroy_tasks()[0]["ansible.builtin.assert"]["that"]
        )
    except UndefinedError:
        return False


def state_objects_task() -> dict[str, Any]:
    return next(
        task
        for task in load_yaml_any(
            str(
                PROJECT_ROOT
                / "roles/web-svc-seaweedfs/tasks/utils/workspace/destroy.yml"
            )
        )
        if "workspace_state_objects" in task.get("ansible.builtin.set_fact", {})
    )


def produced_state_objects(present: bool, state_files: list[str]) -> Any:
    """Args:
    present: whether the workspace bucket is still there.
    state_files: what ``seaweedfs_bucket_state_files`` finds in the listing.

    Returns:
        ``workspace_state_objects`` as the SeaweedFS destroy renders it, with
        native types as ansible-core renders a lone expression.
    """
    env = NativeEnvironment(undefined=StrictUndefined)
    env.filters["seaweedfs_bucket_state_files"] = lambda _listing: state_files
    env.filters["bool"] = to_bool
    return env.from_string(
        state_objects_task()["ansible.builtin.set_fact"]["workspace_state_objects"]
    ).render(
        _seaweedfs_ws_bucket_present=present,
        _seaweedfs_ws_objects={"stdout": ""},
    )


class TestTheDestroyOrder(unittest.TestCase):
    def test_destroy_removes_nothing_while_state_remains(self) -> None:
        tasks = destroy_tasks()
        guard = tasks[0]["ansible.builtin.assert"]["that"]
        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        for count, accepted in ((0, True), (1, False), ("0", False)):
            with self.subTest(count=count):
                self.assertEqual(
                    all(
                        env.compile_expression(condition)(workspace_state_objects=count)
                        for condition in guard
                    ),
                    accepted,
                )

    def test_the_guard_takes_only_the_integer_the_seaweedfs_destroy_produces(
        self,
    ) -> None:
        task = state_objects_task()
        self.assertIs(task["delegate_facts"], True)
        self.assertEqual(task["loop"], "{{ ansible_play_hosts_all }}")
        for present, files, accepted in (
            (False, ["x.tfstate"], True),
            (True, [], True),
            (True, ["x.tfstate"], False),
        ):
            with self.subTest(present=present, files=files):
                produced = produced_state_objects(present, files)
                self.assertIsInstance(produced, int)
                self.assertEqual(
                    guard_passes(workspace_state_objects=produced), accepted
                )
        self.assertFalse(guard_passes(), "an undefined count must refuse")
        self.assertFalse(guard_passes(workspace_state_objects="0"))

    def test_destroy_deletes_the_provision_policy_apply_writes(self) -> None:
        written, _ = policy_script(
            apply_task_shell("openbao_workspace_provision_policy"), openbao_provider=""
        )
        deleted, statements = policy_script(
            task_of(destroy_tasks(), "openbao_workspace_provision_policy_delete")[
                "ansible.builtin.shell"
            ]
        )
        self.assertEqual((written, deleted), (f"{A}-provision", f"{A}-provision"))
        self.assertIn("bao policy delete $p >/dev/null", statements)


if __name__ == "__main__":
    unittest.main()
