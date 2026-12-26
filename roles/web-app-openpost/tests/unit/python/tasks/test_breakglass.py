from __future__ import annotations

import json
import re
import sqlite3
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

from jinja2.nativetypes import NativeEnvironment

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any

if TYPE_CHECKING:
    from collections.abc import Callable

ROLE_DIR = PROJECT_ROOT / "roles/web-app-openpost"
SQL = Path(__file__).with_name("fixtures")
EMAIL = "admin+openpost-breakglass@example.org"
PASSWORD = "inventory password"
WORKSPACE = "Example"


class DeployError(RuntimeError):
    pass


class OpenPost:
    def __init__(self) -> None:
        self.database = sqlite3.connect(":memory:")
        self.second_factors: set[str] = set()
        self.workspaces: list[dict] = []
        self.signed_in: Callable[[], object] = lambda: None
        self.execute(SQL / "users.sql", {})
        self.execute(SQL / "identities.sql", {})

    def execute(self, path: Path, arguments: dict) -> sqlite3.Cursor:
        statement = re.sub(r"%\((\w+)\)s", r":\1", read_text(str(path)))
        return self.database.execute(statement, arguments)

    def accounts(self) -> dict[str, tuple[int, str, bool]]:
        rows = self.execute(SQL / "accounts.sql", {})
        return {
            email: (user, password, bool(admin))
            for user, email, password, admin in rows
        }

    def add(self, email: str, password: str, admin: bool) -> None:
        account = {"email": email, "password_hash": password, "is_admin": admin}
        self.execute(SQL / "register.sql", account)

    def sign_in_through_keycloak(self, email: str) -> None:
        self.add(email, "", admin=False)
        self.execute(SQL / "link.sql", {"email": email})

    def admins(self) -> list[str]:
        return [email for email, (_, _, admin) in self.accounts().items() if admin]

    def query(self, path: str, arguments: dict) -> str:
        return f"UPDATE {self.execute(Path(path), arguments).rowcount}"

    def login(self, body: dict) -> tuple[int, object]:
        accounts = self.accounts()
        if body["email"] not in accounts:
            return 401, {}
        user_id, password, admin = accounts[body["email"]]
        if password != body["password"]:
            return 401, {}
        if body["email"] in self.second_factors:
            return 200, {"requires_mfa": True, "mfa_token": "challenge"}
        user = {"id": user_id, "is_admin": admin}
        self.signed_in()
        return 200, {"token": "session", "requires_mfa": False, "user": user}

    def register(self, body: dict) -> tuple[int, object]:
        accounts = self.accounts()
        if body["email"] in accounts:
            return 409, {}
        self.add(body["email"], body["password"], admin=not accounts)
        return self.login(body)

    def answer(self, method: str, path: str, body: dict) -> tuple[int, object]:
        if path == "/api/v1/auth/login":
            return self.login(body)
        if path == "/api/v1/auth/register":
            return self.register(body)
        if (method, path) == ("POST", "/api/v1/workspaces"):
            self.workspaces.append(body)
        return 200, self.workspaces


class Deploy:
    def __init__(self, openpost: OpenPost) -> None:
        self.openpost = openpost
        self.environment = NativeEnvironment()
        self.environment.filters.update(
            bool=bool,
            combine=lambda left, right: {**left, **right},
            from_json=json.loads,
            to_json=json.dumps,
            bcrypt_hash=lambda password, _salt: password,
        )
        self.environment.tests.update(
            changed=lambda result: result["changed"],
            skipped=lambda result: result["skipped"],
            search=lambda text, pattern: bool(re.search(pattern, text)),
        )
        self.facts = {
            "lookup": lambda *terms: terms,
            "application_id": "web-app-openpost",
            "role_path": str(ROLE_DIR),
            "MASK_CREDENTIALS_IN_LOGS": False,
            "OPENPOST_NETNS_PYTHON": [],
            "OPENPOST_HOST_NODE": "localhost",
            "OPENPOST_NETNS_URL": "",
            "OPENPOST_API_HEADERS": {},
            "OPENPOST_ADMIN_EMAIL": EMAIL,
            "OPENPOST_ADMIN_PASSWORD": PASSWORD,
            "OPENPOST_ADMIN_USERNAME": "openpost-breakglass",
            "OPENPOST_ORGANISATION_WORKSPACE": WORKSPACE,
        }

    def render(self, value: object, scope: dict) -> object:
        if isinstance(value, dict):
            return {key: self.render(item, scope) for key, item in value.items()}
        if isinstance(value, list):
            return [self.render(item, scope) for item in value]
        if isinstance(value, str):
            return self.environment.from_string(value).render(**scope)
        return value

    def holds(self, conditions: object, scope: dict) -> bool:
        listed = conditions if isinstance(conditions, list) else [conditions]
        return all(
            self.environment.compile_expression(str(condition))(**scope)
            for condition in listed
        )

    def request(self, call: dict) -> dict:
        if call.get("netns_request_skip"):
            return {"changed": False, "skipped": True}
        body = call.get("netns_request_body", {})
        status, content = self.openpost.answer(
            call["netns_request_method"],
            call["netns_request_url"],
            body if isinstance(body, dict) else json.loads(body),
        )
        if status not in call["netns_request_status"]:
            raise DeployError(f"{call['netns_request_url']} answered {status}")
        return {
            "status": status,
            "content": json.dumps(content),
            "changed": status in call.get("netns_request_changed", []),
            "skipped": False,
        }

    def play(self, name: str) -> None:
        for task in load_yaml_any(str(ROLE_DIR / "tasks" / name)):
            scope = {**self.facts, **task.get("vars", {})}
            scope.update(self.render(task.get("vars", {}), scope))
            if not self.holds(task.get("when", True), scope):
                continue
            included = task.get("ansible.builtin.include_tasks") or task.get(
                "include_tasks"
            )
            if included and "netns_request" in included:
                self.facts[scope["netns_request_result"]] = self.request(scope)
            elif included:
                self.play(included)
            elif "database_query" in task:
                call = self.render(task["database_query"], scope)
                stdout = self.openpost.query(call["query_file"], call["named_args"])
                changed = self.environment.compile_expression(task["changed_when"])
                result = {"stdout": stdout}
                self.facts[task["register"]] = {
                    **result,
                    "changed": changed(**{task["register"]: result}),
                }
            elif "ansible.builtin.fail" in task:
                raise DeployError(
                    str(self.render(task["ansible.builtin.fail"]["msg"], scope))
                )
            else:
                self.facts.update(self.render(task["ansible.builtin.set_fact"], scope))


class TestBreakglass(unittest.TestCase):
    def setUp(self) -> None:
        self.openpost = OpenPost()
        self.addCleanup(self.openpost.database.close)

    def deploy(self) -> None:
        Deploy(self.openpost).play("03_breakglass.yml")

    def test_the_first_deploy_creates_the_admin_and_the_workspace(self) -> None:
        self.deploy()
        self.assertEqual(self.openpost.admins(), [EMAIL])
        self.assertEqual(self.openpost.workspaces, [{"name": WORKSPACE}])

    def test_a_second_deploy_changes_nothing(self) -> None:
        self.deploy()
        before = list(self.openpost.database.iterdump())
        self.deploy()
        self.assertEqual(list(self.openpost.database.iterdump()), before)
        self.assertEqual(len(self.openpost.workspaces), 1)

    def test_a_person_who_signed_in_first_does_not_cost_the_admin_rights(
        self,
    ) -> None:
        self.openpost.sign_in_through_keycloak("early@example.org")
        self.deploy()
        self.assertEqual(self.openpost.admins(), [EMAIL])

    def test_an_account_of_single_sign_on_never_becomes_admin(self) -> None:
        self.openpost.sign_in_through_keycloak(EMAIL)
        with self.assertRaises(DeployError) as failure:
            self.deploy()
        self.assertIn("single sign-on", str(failure.exception))
        self.assertEqual(self.openpost.admins(), [])

    def test_the_rights_go_to_the_account_that_signed_in(self) -> None:
        self.openpost.add("early@example.org", "secret", admin=True)
        self.openpost.add(EMAIL, PASSWORD, admin=False)

        def reassign() -> None:
            self.openpost.execute(SQL / "move.sql", {"old": EMAIL, "new": "moved"})
            self.openpost.add(EMAIL, "of somebody else", admin=False)

        self.openpost.signed_in = reassign
        self.deploy()
        self.assertEqual(self.openpost.admins(), ["early@example.org", "moved"])

    def test_a_password_changed_in_the_desk_is_set_back(self) -> None:
        self.openpost.add(EMAIL, "changed in the desk", admin=True)
        self.deploy()
        self.assertEqual(
            self.openpost.login({"email": EMAIL, "password": PASSWORD})[0], 200
        )

    def test_a_second_factor_stops_the_deploy_with_the_reason(self) -> None:
        self.deploy()
        self.openpost.second_factors.add(EMAIL)
        with self.assertRaises(DeployError) as failure:
            self.deploy()
        self.assertIn("second factor", str(failure.exception))
