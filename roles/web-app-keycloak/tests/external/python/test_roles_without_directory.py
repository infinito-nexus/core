"""The role of a member whose account exists in Keycloak only, on a real Keycloak.

External because it pulls the images of Keycloak and PostgreSQL the roles pin. The
fault lies in the user cache of that server, which no stand-in has.
"""

# covers: roles/web-app-keycloak/files/python/workspace/direct_roles.py
# covers: roles/web-app-keycloak/files/python/workspace/members.py
# covers: roles/web-app-keycloak/files/python/workspace/organization.py

from __future__ import annotations

import importlib
import os
import tempfile
import unittest
import uuid
from pathlib import Path

from tests.utils.compose_lab import Stack

from ._keycloak_lab import MEMBERS, REALM, KeycloakLab, workspace_roles

members = importlib.import_module("members")
_harness = importlib.import_module(
    "roles.web-app-keycloak.tests.unit.python.files.workspace.test_members"
)


@unittest.skipUnless(
    os.environ.get("GITHUB_ACTIONS") == "true", "pulls and starts Keycloak"
)
class TestRolesWithoutDirectory(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        stack = Stack(cls.folder)
        cls.lab = KeycloakLab(stack)
        cls.addClassCleanup(stack.stop)
        stack.pull(cls("test_a_role_the_task_gives_is_in_the_token"))
        cls.lab.start()
        cls.lab.add_shop()
        (cls.folder / "client-secret").write_text(cls.lab.secret)

    def setUp(self) -> None:
        self.names = iter(("ann", "ben", "cas"))
        self.tag = uuid.uuid4().hex[:8].translate(str.maketrans("0", "x"))

    def account(self) -> tuple[str, str]:
        """
        Returns:
            The name and the id of a new account that exists in Keycloak only.
        """
        name = f"{next(self.names)}{self.tag}"
        return name, self.lab.add_user(name)

    def workspace(self) -> tuple[str, str]:
        """
        Returns:
            The id of a new workspace and the id of its organization.
        """
        workspace = str(uuid.uuid4())
        return workspace, self.lab.add_workspace(workspace)

    def task(self, action: str, workspace: str, **values: str) -> list[str]:
        """
        Args:
            action: MEMBERS_ACTION.
            workspace: WORKSPACE.
            values: further variables of the task.

        Returns:
            The lines the shipped member task printed.
        """
        env = {
            "KC_URL": self.lab.url(),
            "KC_REALM": REALM,
            "KC_CLIENT_ID": MEMBERS,
            "KC_CLIENT_SECRET_FILE": str(self.folder / "client-secret"),
            "KC_RBAC_GROUP_ROOT": "/roles",
            "KC_SIGN_IN_GROUP": _harness.SIGN_IN,
            "KC_EMAIL_CLAIM_SOURCE": "email",
            "MEMBERS_ROSTER_FILE": str(self.folder / "roster.json"),
            "WORKSPACE": workspace,
            "MEMBERS_ACTION": action,
            **values,
        }
        lines: list[str] = []
        members.run("prepare", env, lines.append)
        lines.append(members.run("settle", env, lines.append))
        return lines

    def roles(self, name: str) -> list[str]:
        """
        Args:
            name: an account.

        Returns:
            The workspace roles in the token of a new sign-in.
        """
        return workspace_roles(self.lab.sign_in(name))

    def test_a_role_the_task_gives_is_in_the_token(self) -> None:
        name, user = self.account()
        workspace, _ = self.workspace()
        self.assertEqual(self.roles(name), [])
        self.task("add", workspace, WORKSPACE_MEMBER=user)
        session = self.lab.sign_in(name)
        self.assertEqual(workspace_roles(session), [f"{workspace}:Owner"])
        self.assertEqual(
            workspace_roles(self.lab.refresh(session)), [f"{workspace}:Owner"]
        )

    def test_a_role_survives_a_restart_and_emptied_caches(self) -> None:
        name, user = self.account()
        workspace, _ = self.workspace()
        self.task("add", workspace, WORKSPACE_MEMBER=user)
        self.lab.restart()
        self.assertEqual(self.roles(name), [f"{workspace}:Owner"])
        for cache in ("clear-user-cache", "clear-realm-cache"):
            with self.subTest(cache):
                self.lab.admin().call("POST", cache)
                self.assertEqual(self.roles(name), [f"{workspace}:Owner"])

    def test_a_role_given_in_the_console_arrives_with_the_next_task(self) -> None:
        name, user = self.account()
        workspace, org = self.workspace()
        self.lab.join(org, user, "Admin")
        self.assertEqual(
            self.roles(name),
            [],
            "this Keycloak lists the groups of an organization from its user "
            "cache: direct_roles.py is no longer needed",
        )
        self.task("sync", workspace)
        self.assertEqual(self.roles(name), [f"{workspace}:Admin"])

    def test_a_changed_role_replaces_the_old_one(self) -> None:
        _, owner = self.account()
        name, user = self.account()
        workspace, org = self.workspace()
        self.task("add", workspace, WORKSPACE_MEMBER=owner)
        self.lab.join(org, user, "Admin")
        self.task("sync", workspace)
        self.task("role", workspace, WORKSPACE_MEMBER=user, WORKSPACE_ROLE="Viewer")
        self.assertEqual(self.roles(name), [f"{workspace}:Viewer"])

    def test_leaving_one_workspace_leaves_the_other_alone(self) -> None:
        _, owner = self.account()
        name, user = self.account()
        first, first_org = self.workspace()
        second, _ = self.workspace()
        self.task("add", first, WORKSPACE_MEMBER=owner)
        self.lab.join(first_org, user, "Viewer")
        self.task("sync", first)
        self.task("add", second, WORKSPACE_MEMBER=user)
        self.assertEqual(
            self.roles(name), sorted([f"{first}:Viewer", f"{second}:Owner"])
        )
        self.task("remove", first, WORKSPACE_MEMBER=user)
        self.assertEqual(self.roles(name), [f"{second}:Owner"])

    def test_the_next_task_takes_the_role_of_who_left_in_the_console(self) -> None:
        _, owner = self.account()
        name, user = self.account()
        workspace, org = self.workspace()
        self.task("add", workspace, WORKSPACE_MEMBER=owner)
        self.lab.join(org, user, "Admin")
        self.task("sync", workspace)
        self.lab.admin().call("DELETE", f"organizations/{org}/members/{user}")
        self.assertEqual(self.roles(name), [f"{workspace}:Admin"])
        self.task("sync", workspace)
        self.assertEqual(self.roles(name), [])

    def test_apply_takes_the_role_of_who_was_removed_in_the_console(self) -> None:
        name, user = self.account()
        workspace, org = self.workspace()
        self.task("add", workspace, WORKSPACE_MEMBER=user)
        self.lab.admin().call("DELETE", f"organizations/{org}/members/{user}")
        self.assertEqual(self.roles(name), [f"{workspace}:Owner"])
        self.lab.add_workspace(workspace)
        self.assertEqual(self.roles(name), [])


if __name__ == "__main__":
    unittest.main()
