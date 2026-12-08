from __future__ import annotations

import json
import shlex
import subprocess
from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.roles.mapping import ROLE_FILE_TASKS_ROTATE

if TYPE_CHECKING:
    from pathlib import Path

    from .schema import Credential, Role

PLAYBOOK = "playbook-sync.yml"
SWARM_GROUP = "svc-swarm-node"
STEP_LIST = "list"
STEP_START = "start"
STEP_COMPLETE = "complete"
STEP_VERIFY = "verify"
STEPS = (STEP_LIST, STEP_START, STEP_COMPLETE, STEP_VERIFY)


@dataclass(frozen=True)
class Target:
    """
    Args:
        project_root: repository root holding the playbook.
        inventory_file: the inventory Ansible reads.
        host: the host the run is limited to.
        vault_password_file: decrypts the inventory's vault values.
    """

    project_root: Path
    inventory_file: Path
    host: str
    vault_password_file: Path


@dataclass(frozen=True)
class Action:
    """
    Args:
        purpose: what happens, in plain words.
        argv: the command.
    """

    purpose: str
    argv: list[str]

    @property
    def command(self) -> str:
        return shlex.join(self.argv)


def swarm_mode(inventory_file: Path) -> bool:
    """
    Args:
        inventory_file: the inventory Ansible reads.

    Returns:
        True when ``svc-swarm-node`` holds more than one host, the
        ``DEPLOYMENT_MODE`` rule of ``group_vars/all/18_swarm.yml``.
    """
    from ansible.inventory.manager import InventoryManager
    from ansible.parsing.dataloader import DataLoader

    inventory = InventoryManager(loader=DataLoader(), sources=[str(inventory_file)])
    group = inventory.groups.get(SWARM_GROUP)
    return group is not None and len(group.get_hosts()) > 1


def _argv(target: Target, application_id: str, extra: dict[str, object]) -> list[str]:
    extra_vars = {"APPLICATIONS_WHITELIST": [application_id], **extra}
    return [
        "ansible-playbook",
        "-i",
        str(target.inventory_file),
        str(target.project_root / PLAYBOOK),
        "-l",
        target.host,
        "--vault-password-file",
        str(target.vault_password_file),
        "-e",
        json.dumps(extra_vars, sort_keys=True),
        "-e",
        "ASYNC_ENABLED=false",
    ]


def redeploy(target: Target, role: Role) -> Action:
    """
    Args:
        target: where the playbook runs.
        role: the role to redeploy.
    """
    return Action(
        purpose=f"redeploy {role.directory.name} so it reads the inventory again",
        argv=_argv(target, role.application_id, {"sync_scope": "role"}),
    )


def plan(target: Target, role: Role, credential: Credential, step: str) -> list[Action]:
    """
    Args:
        target: where the playbook runs.
        role: the role that owns the credential.
        credential: the credential being rotated.
        step: one of :data:`STEPS`.

    Returns:
        ``start`` and ``complete`` redeploy the role, then run its hook when it
        ships one. ``verify`` runs the hook when there is one, else the generic
        probe. ``list`` runs nothing.
    """
    hook_vars = {
        "sync_scope": "task",
        "sync_task": ROLE_FILE_TASKS_ROTATE.removeprefix("tasks/"),
        "rotation_step": step,
        "rotation_credential": credential.name,
        "rotation_previous": credential.previous,
    }
    hook = Action(
        purpose=f"run {role.directory.name}/{ROLE_FILE_TASKS_ROTATE} for step {step}",
        argv=_argv(target, role.application_id, hook_vars),
    )
    if step in (STEP_START, STEP_COMPLETE):
        return [redeploy(target, role), *([hook] if role.hook else [])]
    if step == STEP_VERIFY:
        if role.hook:
            return [hook]
        return [
            Action(
                purpose=f"probe {role.directory.name} at the address it serves",
                argv=_argv(target, role.application_id, {"sync_scope": "probe"}),
            )
        ]
    return []


def run(action: Action, cwd: Path) -> int:
    """
    Args:
        action: the playbook run.
        cwd: working directory, the repository root.

    Returns:
        The playbook's exit code.
    """
    completed = subprocess.run(action.argv, cwd=cwd, check=False)
    return completed.returncode
