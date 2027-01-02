"""Read the members of many workspaces in one task of a real Semaphore.

External: pulls the images of Semaphore, Keycloak and PostgreSQL from their
registries, since only the real servers show how long such a task takes.
"""

from __future__ import annotations

import importlib
import json
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from tests.external.roles.test_e2e_playwright_spec_secrets_masked import BLOCKER

from ._semaphore_lab import Job, start_with_keycloak

_keycloak = importlib.import_module(
    "roles.web-app-keycloak.tests.external.python._keycloak_lab"
)

WORKSPACES = 50
WRITERS = 8
ROLES = ("Owner", "Operator", "Viewer")
SCRIPTS = "/opt/core/roles/web-app-semaphore/files/shell/repository"
STORE_CYCLE_SECONDS = 60


def seconds(task: dict) -> float:
    """
    Args:
        task: a finished task.

    Returns:
        How long after its order it ended; Semaphore gives a task that ends
        within one report of its runner no start.
    """
    ordered, end = (datetime.fromisoformat(task[key]) for key in ("created", "end"))
    return (end - ordered).total_seconds()


def answers(lines: list[str]) -> list[dict]:
    """
    Args:
        lines: the output of a task, with what Semaphore adds around it.

    Returns:
        The lines the program printed, in their order.
    """
    return [json.loads(line) for line in lines if line.startswith('{"workspace')]


@unittest.skipIf(BLOCKER, BLOCKER)
class TestOneTaskForManyWorkspaces(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.lab, cls.keycloak = start_with_keycloak(cls)
        cls.lab.add_runner(parallel=1)
        cls.ids = [str(uuid.uuid4()) for _ in range(WORKSPACES)]
        with ThreadPoolExecutor(WRITERS) as writers:
            cls.members = dict(
                zip(cls.ids, writers.map(cls.open_workspace, cls.ids), strict=True)
            )
        cls.task, cls.lines = cls.run_task(
            "memberships.sh", '{"workspaces":', WORKSPACES=",".join(cls.ids)
        )

    @classmethod
    def open_workspace(cls, workspace: str) -> dict[str, str]:
        """
        Args:
            workspace: the id of a new workspace.

        Returns:
            The role of each of its members, who are members of no other one.
        """
        org = cls.keycloak.add_workspace(workspace)
        placed = {}
        for role in ROLES:
            user = cls.keycloak.add_user(uuid.uuid4().hex[:12].replace("0", "x"))
            cls.keycloak.join(org, user, role)
            placed[user] = role
        return placed

    @classmethod
    def run_task(cls, script: str, last: str, **values: str) -> tuple[dict, list[str]]:
        """
        Args:
            script: a script of the role.
            last: how the last line of its answer starts.
            values: the answers of its survey.

        Returns:
            The finished task and the lines it printed.
        """
        variables = {
            "INFINITO_SRC_DIR": "/opt/core",
            "KC_URL": _keycloak.INSIDE,
            "KC_REALM": _keycloak.REALM,
            "KC_CLIENT_ID": _keycloak.MEMBERS,
            "KC_CLIENT_SECRET": cls.keycloak.secret,
        }
        job = Job(SCRIPTS, script, tuple(values), variables)
        project, template = cls.lab.add_project(script, job)
        task = cls.lab.order(cls.lab.admin, project, template, **values)
        return cls.lab.answer(project, task, last)

    def test_every_workspace_is_answered_with_its_own_members(self) -> None:
        self.assertEqual(self.task["status"], "success", self.lines[-5:])
        *found, counts = answers(self.lines)
        self.assertEqual([a["workspace"] for a in found], self.ids)
        for answer in found:
            held = {m["id"]: m["groups"] for m in answer["members"]}
            placed = self.members[answer["workspace"]]
            self.assertEqual(held, {user: [role] for user, role in placed.items()})
        self.assertEqual(
            counts,
            {
                "workspaces": WORKSPACES,
                "answered": WORKSPACES,
                "absent": 0,
                "failed": 0,
            },
        )

    def test_one_run_ends_within_the_minute_the_store_asks_in(self) -> None:
        taken = seconds(self.task)
        print(f"{WORKSPACES} workspaces answered {taken:.1f} s after the order")
        self.assertLess(taken, STORE_CYCLE_SECONDS)

    def test_the_task_for_one_workspace_still_gives_the_same_line(self) -> None:
        task, lines = self.run_task(
            "members.sh",
            '{"workspace":',
            WORKSPACE=self.ids[0],
            MEMBERS_ACTION="list",
            WORKSPACE_SUSPENDED="false",
        )
        self.assertEqual(task["status"], "success", lines[-5:])
        self.assertEqual(answers(lines), answers(self.lines)[:1])

    def test_the_output_holds_no_secret(self) -> None:
        self.assertNotIn(self.keycloak.secret, "\n".join(self.lines))


if __name__ == "__main__":
    unittest.main()
