"""One person with a role in each of two workspaces, on a real Keycloak and a real Semaphore.

External: pulls the images of Semaphore, Keycloak and PostgreSQL from their
registries, since only the real servers show what the person may do.
"""

# covers: roles/web-app-semaphore/files/shell/repository/members.sh
# covers: roles/web-app-semaphore/files/python/semaphore_members.py
# covers: roles/web-app-semaphore/files/sql/workspace/open.sql
# covers: roles/web-app-keycloak/files/python/workspace/**

from __future__ import annotations

import importlib
import os
import subprocess
import sys
import unittest
import uuid
from pathlib import Path
from typing import NamedTuple

from tests.external.roles.test_e2e_playwright_spec_secrets_masked import BLOCKER
from utils.cache.files import PROJECT_ROOT

from ._semaphore_lab import (
    ADMIN,
    LAB_NAME,
    ROLE,
    WAIT,
    Client,
    start_with_keycloak,
)

KEYCLOAK = "roles.web-app-keycloak.tests"
_keycloak = importlib.import_module(f"{KEYCLOAK}.external.python._keycloak_lab")
SIGN_IN = importlib.import_module(
    f"{KEYCLOAK}.unit.python.files.workspace._workspace_fake"
).SIGN_IN
semaphore_members = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.test_semaphore_members"
).load_members()
SCRIPT = ROLE / "files/shell/repository/members.sh"
SECONDS = 60


class Workspace(NamedTuple):
    """
    Args:
        id: the workspace id.
        org: its organization in Keycloak.
        project: its project in Semaphore.
        template: a template of that project.
    """

    id: str
    org: str
    project: int
    template: int


class Person(NamedTuple):
    """
    Args:
        name: the username in both servers.
        id: the id in Keycloak.
        client: what they do in Semaphore with their own token.
    """

    name: str
    id: str
    client: Client


@unittest.skipIf(BLOCKER, BLOCKER)
class TestOnePersonInTwoWorkspaces(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.lab, cls.keycloak = start_with_keycloak(cls)
        cls.keycloak.add_shop()
        cls.sign_in_group = cls.add_groups(SIGN_IN)

    @classmethod
    def add_groups(cls, path: str) -> str:
        """
        Args:
            path: the path of a group the realm need not hold yet.

        Returns:
            Its id.
        """
        kc = cls.keycloak.admin()
        parent = "groups"
        for name in path.strip("/").split("/"):
            held = {g["name"]: g["id"] for g in kc.call("GET", parent)[0]}
            group = held.get(name) or kc.call("POST", parent, {"name": name})[1]
            parent = f"groups/{group}/children"
        return group

    def setUp(self) -> None:
        self.owner, self.person = self.add_person(), self.add_person()
        self.first, self.second = self.open_workspace(), self.open_workspace()

    def add_person(self) -> Person:
        """
        Returns:
            Somebody new with an account in both servers, who may sign in to Semaphore.
        """
        name = uuid.uuid4().hex[:12].replace("0", "x")
        user = self.keycloak.add_user(name)
        self.keycloak.admin().call("PUT", f"users/{user}/groups/{self.sign_in_group}")
        return Person(name, user, self.lab.add_account(name)[1])

    def open_workspace(self) -> Workspace:
        """
        Returns:
            A new workspace that ``owner`` owns, with the project of its runner.
        """
        workspace = str(uuid.uuid4())
        org = self.keycloak.add_workspace(workspace)
        project, template = self.lab.add_project(f"ws-{workspace}", WAIT)
        self.add_runner_row(f"ws-{workspace}", project)
        opened = Workspace(workspace, org, project, template)
        self.task(opened, "add", WORKSPACE_MEMBER=self.owner.id)
        return opened

    def database(self) -> dict[str, str]:
        """
        Returns:
            How the ``members`` task reaches the database of Semaphore.
        """
        host, port = self.lab.compose("port", "database", "5432").strip().split(":")
        return {
            "SEMAPHORE_DB_HOST": host,
            "SEMAPHORE_DB_PORT": port,
            "SEMAPHORE_DB": "semaphore",
            "SEMAPHORE_DB_USER": "semaphore",
            "SEMAPHORE_DB_PASS": self.lab.password,
        }

    def add_runner_row(self, name: str, project: int) -> None:
        """
        Args:
            name: the name of a runner.
            project: its project, which ``templates/sql/workspace/runner.sql.j2``
                writes the same way.
        """
        connection = semaphore_members.connect(self.database())
        self.addCleanup(connection.close)
        with connection, connection.cursor() as cursor:
            cursor.execute(
                "INSERT INTO public.runner (project_id, token, webhook, "
                "max_parallel_tasks, name, active, is_default) "
                "VALUES (%s, %s, '', 1, %s, TRUE, FALSE)",
                (project, uuid.uuid4().hex, name),
            )

    def task(self, workspace: Workspace, action: str, **values: str) -> str:
        """
        Args:
            workspace: whose members change.
            action: MEMBERS_ACTION.
            values: further answers of the survey.

        Returns:
            What the shipped script printed.
        """
        done = subprocess.run(
            ["bash", str(SCRIPT)],
            env={
                "PATH": f"{Path(sys.executable).parent}{os.pathsep}{os.environ['PATH']}",
                "INFINITO_SRC_DIR": str(PROJECT_ROOT),
                "WORKSPACE": workspace.id,
                "MEMBERS_ACTION": action,
                "WORKSPACE_SUSPENDED": "false",
                "KC_URL": self.keycloak.url(),
                "KC_REALM": _keycloak.REALM,
                "KC_CLIENT_ID": _keycloak.MEMBERS,
                "KC_CLIENT_SECRET": self.keycloak.secret,
                "KC_RBAC_GROUP_ROOT": SIGN_IN.rsplit("/", 2)[0],
                "KC_SIGN_IN_GROUP": SIGN_IN,
                "KC_EMAIL_CLAIM_SOURCE": "email",
                "SEMAPHORE_API_URL": f"{self.lab.url('semaphore', 3000)}/api",
                "SEMAPHORE_ADMIN_USERNAME": ADMIN,
                "SEMAPHORE_API_TOKEN_NAME": LAB_NAME,
                "SEMAPHORE_STORE_USERNAME": "store",
                **self.database(),
                **values,
            },
            capture_output=True,
            text=True,
            timeout=SECONDS,
            check=False,
        )
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def enter(self, workspace: Workspace, role: str) -> None:
        """
        Args:
            workspace: what ``person`` joins.
            role: the role they get there.
        """
        self.keycloak.join(workspace.org, self.person.id, role)
        self.task(workspace, "sync")

    def roles(self) -> list[str]:
        """
        Returns:
            The workspace roles in the token of a new sign-in of ``person``.
        """
        return _keycloak.workspace_roles(self.keycloak.sign_in(self.person.name))

    def may(self, workspace: Workspace) -> tuple[bool, bool]:
        """
        Args:
            workspace: a workspace.

        Returns:
            Whether Semaphore lets ``person`` see its tasks and start one.
        """
        path = f"/project/{workspace.project}/tasks"
        order = {"template_id": workspace.template}
        return self.allows("GET", path), self.allows("POST", path, order)

    def allows(self, method: str, path: str, body: dict | None = None) -> bool:
        """
        Args:
            method: the HTTP method.
            path: the path below the API root.
            body: the JSON body, None to send none.

        Returns:
            Whether the server does it for ``person`` instead of refusing.
        """
        try:
            self.person.client.call(method, path, body)
        except AssertionError as refused:
            self.assertRegex(str(refused), r"answered (403|404)")
            return False
        return True

    def signs_in(self) -> bool:
        """
        Returns:
            Whether ``person`` still holds the group Semaphore asks for.
        """
        found = self.keycloak.admin().call("GET", f"users/{self.person.id}/groups")[0]
        return SIGN_IN in [group["path"] for group in found]

    def test_the_database_names_every_open_workspace_and_nothing_else(self) -> None:
        self.add_runner_row("ws-of-nobody", self.first.project)
        listed = self.lab.query("workspace/open.sql").split()
        opened = {f"ws-{one.id}" for one in (self.first, self.second)}
        self.assertLessEqual(opened, set(listed))
        self.assertNotIn("ws-of-nobody", listed)

    def test_each_role_counts_in_its_own_workspace_alone(self) -> None:
        self.enter(self.first, "Operator")
        self.assertEqual(self.may(self.first), (True, True))
        self.assertEqual(self.may(self.second), (False, False))
        self.enter(self.second, "Viewer")
        self.assertEqual(
            self.roles(),
            sorted([f"{self.first.id}:Operator", f"{self.second.id}:Viewer"]),
        )
        self.assertEqual(self.may(self.first), (True, True))
        self.assertEqual(self.may(self.second), (True, False))

    def test_leaving_one_workspace_leaves_the_other_alone(self) -> None:
        for left, kept in ((self.first, self.second), (self.second, self.first)):
            with self.subTest(left="first" if left is self.first else "second"):
                self.person = self.add_person()
                self.enter(left, "Admin")
                self.enter(kept, "Operator")
                self.task(left, "remove", WORKSPACE_MEMBER=self.person.id)
                self.assertEqual(self.roles(), [f"{kept.id}:Operator"])
                self.assertEqual(self.may(left), (False, False))
                self.assertEqual(self.may(kept), (True, True))
                self.assertTrue(self.signs_in())
                self.task(kept, "remove", WORKSPACE_MEMBER=self.person.id)
                self.assertEqual(self.roles(), [])
                self.assertEqual(self.may(kept), (False, False))
                self.assertFalse(self.signs_in())

    def test_a_change_in_one_workspace_leaves_the_other_alone(self) -> None:
        self.enter(self.first, "Operator")
        self.enter(self.second, "Operator")
        self.task(
            self.first,
            "role",
            WORKSPACE_MEMBER=self.person.id,
            WORKSPACE_ROLE="Billing",
        )
        self.assertEqual(self.may(self.first), (False, False))
        self.task(self.first, "sync", WORKSPACE_SUSPENDED="true")
        self.assertEqual(self.may(self.second), (True, True))
        self.assertEqual(
            self.roles(),
            sorted([f"{self.first.id}:Billing", f"{self.second.id}:Operator"]),
        )


if __name__ == "__main__":
    unittest.main()
