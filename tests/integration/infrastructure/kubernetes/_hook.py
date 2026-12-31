from __future__ import annotations

import json
import subprocess
import sys
from typing import TYPE_CHECKING, Any, ClassVar

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from ._pod_tasks import FIXTURES, PodTasks, _conditions, _flat, load

if TYPE_CHECKING:
    import unittest
    from collections.abc import Mapping

SYNC = "tasks/utils/rbac/sync.yml"
REGISTER = PROJECT_ROOT / "tasks" / "utils" / "rbac" / "sync" / "register.yml"
RUNNER = PROJECT_ROOT / "roles" / "sys-ctl-mtn-rbac-sync" / ROLE_FILE_VARS_MAIN
INCLUDE = "ansible.builtin.include_tasks"
FACTS = "ansible.builtin.set_fact"


class PodHook:
    """The RBAC hook of one role, and the pod it acts on.

    Args:
        case: the running test, which cleans up.
        job: the role and the index of its variant.
        file: its task file, below ``tasks``, that registers the hook.
        user: name and number of the user the pod runs as, as ``NAME:NUMBER``.

    Attributes:
        facts: what the registration sets for the task that runs the hook.
    """

    def __init__(
        self,
        case: unittest.TestCase,
        job: tuple[str, int],
        file: str,
        user: str,
    ) -> None:
        role, _ = job
        self.role = role
        self.pod = PodTasks(case, job, user, {})
        calls = _flat(load(PROJECT_ROOT / "roles" / role / "tasks" / file))
        self._know(next(t for t in calls if SYNC in str(t.get(INCLUDE)))["vars"])
        host = self.pod.render("{{ rbac_sync_kind }}") == "host"
        self._know(
            {
                "application_id": role,
                "rbac_sync_argv": [] if host else ["sh"],
                "rbac_sync_env": {},
                "rbac_sync_members_env": [],
                "rbac_sync_modules": [],
                "rbac_sync_roles": [],
                "rbac_sync_script": read_text(
                    str(FIXTURES / ("_hook.py" if host else "hook.sh"))
                ),
            }
        )
        self.facts: dict[str, Any] = {}
        for task in load(REGISTER):
            met = all(
                self.pod.render(f"{{{{ {when} }}}}") for when in _conditions(task)
            )
            if FACTS in task and met:
                self.facts |= self.pod.templar.template(task[FACTS])
                self._know(self.facts)

    def _know(self, variables: Mapping[str, Any]) -> None:
        templar = self.pod.templar
        templar.available_variables = {**templar.available_variables, **variables}

    def run(self) -> subprocess.CompletedProcess[str]:
        """
        Returns:
            The run of the deploy, with a stand-in for the script of the role.
        """
        root = self.pod.root / "rbac"
        hook = root / "hooks" / self.role
        hook.mkdir(parents=True)
        tasks = _flat(load(REGISTER))
        written = next(t for t in tasks if "rbac_sync_hook" in t.get("vars", {}))
        self._know(written["vars"])
        for item in self.pod.templar.template(written["loop"]):
            (hook / item["name"]).write_text(item["content"])
        config = {
            "container_bin": str(self.pod.root / "container"),
            "ldap": None,
            "timeout_seconds": 60,
        }
        (root / "config.json").write_text(json.dumps(config))
        for item in load(RUNNER)["RBAC_SYNC_RUNNER_FILES"]:
            (root / item["dest"]).symlink_to(PROJECT_ROOT / item["src"])
        given = ["--directory", str(root), "--only", self.role]
        return subprocess.run(
            [sys.executable, "script.py", *given, "--members-file", "/dev/stdin"],
            input="{}",
            cwd=root,
            env={**self.pod.env, "PYTHONPATH": str(root)},
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )


class RoleMembersCase:
    """Run the RBAC hook of a role against its pod; mix it into a ``unittest.TestCase``.

    Attributes:
        job: the role and the index of its variant.
        file: its task file, below ``tasks``, that registers the hook.
        user: name and number of the user the pod runs as, as ``NAME:NUMBER``.
    """

    job: ClassVar[tuple[str, int]]
    file: ClassVar[str]
    user: ClassVar[str]

    def test_the_deploy_hands_the_members_of_the_roles_to_the_pod(self) -> None:
        done = PodHook(self, self.job, self.file, self.user).run()
        role, _ = self.job
        self.assertEqual(f"[{role}] reached the pod\n", done.stdout, done.stderr)
