from __future__ import annotations

import io
import json
import sys
import tempfile
import types
import unittest
import unittest.mock as mock
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime, timedelta
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from tests.utils.openbao_stub import OpenBaoStub
from utils import openbao_client
from utils.cache.files import read_text
from utils.openbao_client import OpenBaoClient, OpenBaoError

from ._semaphore_fake import PYTHON_DIR, FakeSemaphore, load_project, platform_spec

TOKEN = "s.rotation-task-token"
NOW = datetime(2026, 11, 13, 9, 0, 0, tzinfo=UTC)
EXPIRES_AT = "2026-11-27T09:00:00+00:00"
GITEA_TOKEN = "g" * 40
SEMAPHORE_TOKEN = "5" * 44
STORE = "store"
WORKSPACES = "Infinito.Nexus Workspaces"
ROTATION = "rotate store credentials"


def load_rotation():
    """Returns:
    The module ``files/python/rotate_store_credentials.py``.
    """
    spec = spec_from_file_location(
        "rotate_store_credentials", str(PYTHON_DIR / "rotate_store_credentials.py")
    )
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


class FakeCursor:
    def __init__(self, database):
        self.database = database
        self.rows = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params):
        self.database.statements.append(sql.split(" ", 1)[0])
        if sql.startswith("INSERT"):
            token, refused_after, name, username = params
            user = self.database.users.get(username)
            if user is None or user["admin"]:
                self.rows = []
                return
            self.database.tokens.append(
                {
                    "id": token,
                    "user": username,
                    "name": name,
                    "expires_at": refused_after,
                }
            )
            self.rows = [(token,)]
        elif sql.startswith("SELECT"):
            self.rows = [
                (t["name"],) for t in self.database.tokens if t["user"] == params[0]
            ]
        elif "token.id = %s" in sql:
            username, token_id = params
            self.database.tokens = [
                t
                for t in self.database.tokens
                if not (t["user"] == username and t["id"] == token_id)
            ]
        else:
            username, names = params
            self.database.tokens = [
                t
                for t in self.database.tokens
                if not (t["user"] == username and t["name"] in names)
            ]

    def fetchone(self):
        return self.rows[0] if self.rows else None

    def fetchall(self):
        return list(self.rows)


class FakeDatabase:
    """The ``user`` and ``user__token`` tables of Semaphore, as far as the rotation reads them."""

    def __init__(self, tokens=()):
        self.users = {
            STORE: {"id": 7, "admin": False},
            "breakglass-admin": {"id": 1, "admin": True},
        }
        self.tokens = [
            {"id": f"t{index}", "user": user, "name": name, "expires_at": None}
            for index, (user, name) in enumerate(tokens)
        ]
        self.statements = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def cursor(self):
        return FakeCursor(self)

    def names(self, user=STORE):
        return sorted(t["name"] for t in self.tokens if t["user"] == user)


class FakeDatabaseError(Exception):
    """
    Args:
        message: the server's message, as psycopg2 renders it.
        pgcode: the SQLSTATE of the refusal.
    """

    def __init__(self, message, pgcode):
        super().__init__(message)
        self.pgcode = pgcode


class RefusingCursor(FakeCursor):
    def execute(self, sql, params):
        if sql.startswith("INSERT"):
            self.database.refused_token = params[0]
            raise FakeDatabaseError(
                'null value in column "user_id" violates not-null constraint\n'
                f"DETAIL:  Failing row contains ({params[0]}, {params[2]}).",
                "23502",
            )
        super().execute(sql, params)


class DeleteRefusingCursor(FakeCursor):
    def execute(self, sql, params):
        if sql.startswith("DELETE"):
            raise FakeDatabaseError(f"refused to delete ({params[1]})", "40P01")
        super().execute(sql, params)


class DeleteRefusingDatabase(FakeDatabase):
    Error = FakeDatabaseError

    def cursor(self):
        return DeleteRefusingCursor(self)


class RefusingDatabase(FakeDatabase):
    Error = FakeDatabaseError
    closed = False

    def cursor(self):
        return RefusingCursor(self)

    def close(self):
        self.closed = True


class RotationCase(unittest.TestCase):
    def setUp(self):
        self.mod = load_rotation()
        self.stub = OpenBaoStub(
            tokens={TOKEN: ["platform/store/semaphore", "platform/store/gitea"]},
            logins={},
        )
        self.addCleanup(self.stub.close)
        self.client = OpenBaoClient(self.stub.addr, self.stub.cafile, TOKEN)
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.database = FakeDatabase()

    def plan(self, now=NOW):
        spec = self.mod.plan(now, self.scratch.name)
        Path(spec["gitea_store_token_file"]).write_text(
            GITEA_TOKEN + "\n", encoding="utf-8"
        )
        return spec

    def rotate(self, now=NOW, token=SEMAPHORE_TOKEN):
        return self.mod.rotate(
            self.plan(now), self.client, self.database, STORE, lambda size: token
        )

    def entries(self, kind):
        return self.stub.kv.get(f"platform/store/{kind}", [])


class TestTheRotationEntries(RotationCase):
    def test_the_rotation_writes_token_and_expires_at(self):
        lines = self.rotate()
        for kind, token in (("gitea", GITEA_TOKEN), ("semaphore", SEMAPHORE_TOKEN)):
            with self.subTest(kind=kind):
                written = self.entries(kind)
                self.assertEqual(written, [{"token": token, "expires_at": EXPIRES_AT}])
                moment = datetime.fromisoformat(written[0]["expires_at"])
                self.assertEqual(moment.utcoffset(), timedelta(0))
                self.assertEqual(moment - NOW, timedelta(days=14))
        for line in lines:
            self.assertNotIn(GITEA_TOKEN, line)
            self.assertNotIn(SEMAPHORE_TOKEN, line)

    def test_the_gitea_handover_file_is_gone_after_the_run(self):
        spec = self.plan()
        self.mod.rotate(
            spec, self.client, self.database, STORE, lambda size: SEMAPHORE_TOKEN
        )
        self.assertFalse(Path(spec["gitea_store_token_file"]).exists())

    def test_control_a_planted_third_field_fails(self):
        planted = lambda token, expires_at: {  # noqa: E731
            "token": token,
            "expires_at": expires_at,
            "minted_by": "rotation",
        }
        with (
            mock.patch.object(self.mod, "entry", planted),
            self.assertRaisesRegex(self.mod.RotationError, "holds the fields"),
        ):
            self.rotate()
        self.assertEqual((self.entries("gitea"), self.entries("semaphore")), ([], []))

    def test_control_an_expires_at_without_an_offset_fails(self):
        for bare in ("2026-11-27T09:00:00", "2026-11-27T09:00:00Z", "2026-11-27"):
            with self.subTest(expires_at=bare):
                planted = lambda token, expires_at, bare=bare: {  # noqa: E731
                    "token": token,
                    "expires_at": bare,
                }
                with (
                    mock.patch.object(self.mod, "entry", planted),
                    self.assertRaisesRegex(self.mod.RotationError, "numeric offset"),
                ):
                    self.rotate()
                self.assertEqual(self.entries("gitea"), [])

    def test_negative_control_without_the_field_check_a_third_field_is_written(self):
        planted = lambda token, expires_at: {  # noqa: E731
            "token": token,
            "expires_at": expires_at,
            "minted_by": "rotation",
        }
        with (
            mock.patch.object(self.mod, "entry", planted),
            mock.patch.object(self.mod, "entry_findings", lambda candidate: []),
        ):
            self.rotate()
        self.assertIn("minted_by", self.entries("gitea")[0])

    def test_a_short_or_missing_token_is_never_written(self):
        with self.assertRaisesRegex(self.mod.RotationError, "no token of at least 40"):
            self.rotate(token="short")
        self.assertEqual(self.entries("semaphore"), [])
        self.assertEqual(self.database.tokens, [])

    def test_a_doctored_plan_is_refused_before_any_write(self):
        spec = self.plan()
        spec["gitea_store_token_expires_at"] = "2027-11-27T09:00:00+00:00"
        with self.assertRaisesRegex(self.mod.RotationError, "14 days later"):
            self.mod.rotate(
                spec, self.client, self.database, STORE, lambda size: SEMAPHORE_TOKEN
            )
        self.assertEqual((self.entries("gitea"), self.database.tokens), ([], []))

    def test_the_task_token_writes_no_other_path(self):
        with self.assertRaisesRegex(Exception, "HTTP 403"):
            self.client.write(
                "platform", "store/directory/ws-0a", {"token": GITEA_TOKEN}
            )


class TestTheSemaphoreToken(RotationCase):
    def test_the_token_is_named_after_its_expires_at_and_semaphore_refuses_it_after_30_days(
        self,
    ):
        self.rotate()
        minted = next(t for t in self.database.tokens if t["id"] == SEMAPHORE_TOKEN)
        self.assertEqual(minted["name"], f"store-{EXPIRES_AT}")
        self.assertEqual(minted["user"], STORE)
        self.assertEqual(minted["expires_at"] - NOW, timedelta(days=30))

    def test_each_run_revokes_every_store_token_whose_expires_at_passed_and_no_other(
        self,
    ):
        self.database = FakeDatabase(
            tokens=(
                (STORE, "store-2026-11-12T09:00:00+00:00"),
                (STORE, "store-2026-11-13T08:59:59+00:00"),
                (STORE, "store-2026-11-20T09:00:00+00:00"),
                (STORE, "store-2026-11-12T09:00:00"),
                (STORE, "manual"),
                ("breakglass-admin", "store-2026-11-01T09:00:00+00:00"),
            )
        )
        lines = self.rotate()
        self.assertEqual(
            self.database.names(),
            sorted(
                [
                    "manual",
                    "store-2026-11-12T09:00:00",
                    "store-2026-11-20T09:00:00+00:00",
                    f"store-{EXPIRES_AT}",
                ]
            ),
        )
        self.assertEqual(
            self.database.names("breakglass-admin"), ["store-2026-11-01T09:00:00+00:00"]
        )
        self.assertIn("revoked semaphore token store-2026-11-12T09:00:00+00:00", lines)

    def test_a_manual_run_keeps_every_token_whose_expires_at_lies_ahead(self):
        self.rotate()
        self.rotate(now=NOW + timedelta(hours=1), token="6" * 44)
        self.assertEqual(
            self.database.names(),
            [f"store-{EXPIRES_AT}", "store-2026-11-27T10:00:00+00:00"],
        )
        self.rotate(now=NOW + timedelta(days=14, seconds=1), token="7" * 44)
        self.assertEqual(
            self.database.names(),
            ["store-2026-11-27T10:00:00+00:00", "store-2026-12-11T09:00:01+00:00"],
        )

    def test_negative_control_revoking_by_prefix_alone_drops_a_live_token(self):
        self.rotate()
        with mock.patch.object(
            self.mod,
            "expired_names",
            lambda names, now: sorted(n for n in names if n.startswith("store-")),
        ):
            self.rotate(now=NOW + timedelta(hours=1), token="6" * 44)
        self.assertEqual(self.database.names(), [])

    def test_an_admin_store_account_gets_no_token(self):
        self.database.users[STORE]["admin"] = True
        with self.assertRaisesRegex(self.mod.RotationError, "missing or an admin"):
            self.rotate()
        self.assertEqual(self.entries("semaphore"), [])


class TestAFailedOpenBaoWrite(RotationCase):
    def test_a_refused_gitea_write_keeps_the_handover_file(self):
        self.stub.tokens[TOKEN] = ["platform/store/semaphore"]
        spec = self.plan()
        with self.assertRaisesRegex(OpenBaoError, "HTTP 403"):
            self.mod.rotate(
                spec, self.client, self.database, STORE, lambda size: SEMAPHORE_TOKEN
            )
        handover = Path(spec["gitea_store_token_file"])
        self.assertEqual(read_text(str(handover)).strip(), GITEA_TOKEN)
        self.assertEqual(self.database.tokens, [])

    def test_a_refused_semaphore_write_deletes_the_minted_token_and_no_other(self):
        live = "store-2026-11-20T09:00:00+00:00"
        self.database = FakeDatabase(tokens=((STORE, live),))
        self.stub.tokens[TOKEN] = ["platform/store/gitea"]
        with self.assertRaisesRegex(OpenBaoError, "HTTP 403"):
            self.rotate()
        self.assertEqual(self.database.names(), [live])
        self.assertEqual(self.entries("semaphore"), [])

    def test_a_rerun_of_the_same_plan_keeps_the_same_named_row_of_the_first_run(
        self,
    ):
        stored = f"store-{EXPIRES_AT}"
        self.database = FakeDatabase(tokens=((STORE, stored),))
        self.stub.tokens[TOKEN] = ["platform/store/gitea"]
        with self.assertRaisesRegex(OpenBaoError, "HTTP 403"):
            self.rotate()
        self.assertEqual(
            [(t["id"], t["name"]) for t in self.database.tokens], [("t0", stored)]
        )

    def lose_the_semaphore_write(self, commit, reads):
        """
        Args:
            commit: whether OpenBao stores the write whose answer is lost.
            reads: whether the read after it gets an answer.
        """
        answer = self.client.request

        def request(method, path, body):
            if path.endswith("store/semaphore"):
                if method == "POST" and commit:
                    answer(method, path, body)
                if method == "POST" or not reads:
                    raise OpenBaoError("OpenBao at stub is unreachable (TimeoutError)")
            return answer(method, path, body)

        self.client.request = request

    def test_a_write_whose_answer_is_lost_after_the_commit_keeps_the_minted_token(
        self,
    ):
        self.lose_the_semaphore_write(commit=True, reads=True)
        with (
            redirect_stderr(io.StringIO()),
            self.assertRaisesRegex(OpenBaoError, "unreachable"),
        ):
            self.rotate()
        self.assertEqual(self.entries("semaphore")[0]["token"], SEMAPHORE_TOKEN)
        self.assertEqual(self.database.names(), [f"store-{EXPIRES_AT}"])

    def test_a_write_whose_outcome_stays_unknown_keeps_the_minted_token(self):
        self.lose_the_semaphore_write(commit=True, reads=False)
        stderr = io.StringIO()
        with (
            redirect_stderr(stderr),
            self.assertRaisesRegex(OpenBaoError, "unreachable"),
        ):
            self.rotate()
        self.assertEqual(self.database.names(), [f"store-{EXPIRES_AT}"])
        self.assertIn("may hold it", stderr.getvalue())
        self.assertNotIn(SEMAPHORE_TOKEN, stderr.getvalue())

    def test_a_lost_write_openbao_never_stored_deletes_the_minted_token(self):
        self.lose_the_semaphore_write(commit=False, reads=True)
        with self.assertRaisesRegex(OpenBaoError, "unreachable"):
            self.rotate()
        self.assertEqual(self.entries("semaphore"), [])
        self.assertEqual(self.database.names(), [])

    def test_negative_control_without_the_read_back_a_lost_write_strands_openbao(
        self,
    ):
        self.lose_the_semaphore_write(commit=True, reads=True)
        with (
            mock.patch.object(self.mod, "holds_entry", lambda *args: False),
            self.assertRaisesRegex(OpenBaoError, "unreachable"),
        ):
            self.rotate()
        self.assertEqual(self.entries("semaphore")[0]["token"], SEMAPHORE_TOKEN)
        self.assertEqual(self.database.names(), [])

    def test_a_failed_rollback_still_raises_the_write_error_without_the_token(self):
        self.database = DeleteRefusingDatabase()
        self.stub.tokens[TOKEN] = ["platform/store/gitea"]
        stderr = io.StringIO()
        with (
            redirect_stderr(stderr),
            self.assertRaisesRegex(OpenBaoError, "HTTP 403"),
        ):
            self.rotate()
        self.assertNotIn(SEMAPHORE_TOKEN, stderr.getvalue())


class TestADatabaseRefusal(RotationCase):
    def test_main_exits_non_zero_without_printing_the_refused_token(self):
        self.database = RefusingDatabase()
        plan_file = Path(self.scratch.name) / "plan.json"
        plan_file.write_text(json.dumps(self.plan()), encoding="utf-8")
        members = types.ModuleType("semaphore_members")
        members.connect = lambda env: self.database
        stdout, stderr = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict(sys.modules, {"semaphore_members": members}),
            mock.patch.object(
                self.mod,
                "openbao_client",
                lambda env: (openbao_client, self.client),
            ),
            redirect_stdout(stdout),
            redirect_stderr(stderr),
        ):
            code = self.mod.main(
                ["rotate", str(plan_file)], {"SEMAPHORE_STORE_USERNAME": STORE}
            )
        self.assertNotEqual(code, 0)
        self.assertTrue(self.database.closed)
        self.assertGreaterEqual(len(self.database.refused_token), 40)
        for output in (stdout.getvalue(), stderr.getvalue()):
            self.assertNotIn(self.database.refused_token, output)


class TestTheCommandLine(unittest.TestCase):
    def setUp(self):
        self.mod = load_rotation()

    def test_plan_prints_the_extra_variables_of_the_playbook(self):
        stdout = io.StringIO()
        with redirect_stdout(stdout):
            code = self.mod.main(["plan", "/tmp/task"], {}, lambda: NOW)
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(stdout.getvalue()),
            {
                "gitea_store_token_now": "2026-11-13T09:00:00+00:00",
                "gitea_store_token_expires_at": EXPIRES_AT,
                "gitea_store_token_file": "/tmp/task/gitea-token",
            },
        )

    def test_an_unknown_command_is_refused(self):
        stderr = io.StringIO()
        with redirect_stderr(stderr):
            code = self.mod.main(["mint", "x"], {}, lambda: NOW)
        self.assertEqual(code, 2)
        self.assertIn(
            "expects plan <task directory> or rotate <plan file>", stderr.getvalue()
        )


class TestTheRotationTemplate(unittest.TestCase):
    def setUp(self):
        self.mod = load_project()
        self.api = FakeSemaphore(self.mod.ApiError)
        self.changes, self.findings = self.mod.converge(
            self.api, platform_spec(), lambda seconds: None
        )
        self.project_id = self.api.project_id(WORKSPACES)
        self.template = self.api.templates(self.project_id)[ROTATION]

    def rotation_schedules(self):
        """Returns:
        The schedules of the rotation template; the prune template keeps
        its own.
        """
        return [
            s
            for s in self.api.schedules(self.project_id)
            if s["template_id"] == self.template["id"]
        ]

    def test_the_template_runs_the_rotation_script_on_the_platform_inventory(self):
        self.assertEqual(self.template["app"], "infinito-script")
        self.assertEqual(self.template["playbook"], "store-credentials.sh")
        self.assertEqual(json.loads(self.template["arguments"]), [])
        self.assertEqual(self.template["survey_vars"], [])
        self.assertEqual(self.template["runner_tag"], "workspaces")
        repositories = {
            r["id"]: r["name"]
            for r in self.api.objects[(self.project_id, "repositories")]
        }
        self.assertEqual(repositories[self.template["repository_id"]], "inventory")
        self.assertEqual(self.mod.lock_findings(self.template), [])

    def test_the_template_runs_every_7_days(self):
        self.assertEqual(
            [
                (s["template_id"], s["cron_format"], s["active"])
                for s in self.rotation_schedules()
            ],
            [(self.template["id"], "0 4 * * 1", True)],
        )

    def test_the_store_holds_no_grant_on_it(self):
        self.assertEqual(
            self.api.perms.get((self.project_id, self.template["id"]), []), []
        )
        self.assertEqual(self.findings, [])

    def test_negative_control_a_planted_grant_is_a_finding(self):
        self.mod.ensure_grant(
            self.api, self.project_id, self.template["id"], "guest", []
        )
        findings = self.mod.grant_findings(
            self.api,
            self.project_id,
            [e["name"] for e in self.mod.WORKSPACES_TEMPLATES],
            "guest",
        )
        self.assertEqual(
            findings,
            [f"template {ROTATION} of project {self.project_id} carries a grant"],
        )

    def test_a_second_converge_writes_nothing(self):
        self.assertEqual(
            self.mod.converge(self.api, platform_spec(), lambda s: None)[0], []
        )

    def test_a_hand_changed_or_doubled_schedule_is_set_back(self):
        path = f"/project/{self.project_id}/schedules"
        held = self.rotation_schedules()[0]
        self.api.call(
            "PUT",
            f"{path}/{held['id']}",
            {**held, "cron_format": "* * * * *", "active": False},
        )
        self.api.call("POST", path, {**held, "id": None})
        self.mod.converge(self.api, platform_spec(), lambda s: None)
        self.assertEqual(
            [(s["cron_format"], s["active"]) for s in self.rotation_schedules()],
            [("0 4 * * 1", True)],
        )

    def test_the_rotation_identity_names_the_template(self):
        stdout = io.StringIO()
        spec = {
            "url": "http://semaphore",
            "token": "t",
            "workspaces": {"project": WORKSPACES},
        }
        with (
            mock.patch.object(self.mod, "Api", lambda url, token, opener: self.api),
            redirect_stdout(stdout),
        ):
            code = self.mod.main(
                [self.mod.ROTATION_COMMAND],
                io.StringIO(json.dumps(spec)),
                None,
                lambda s: None,
            )
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(stdout.getvalue()),
            {"project_id": self.project_id, "template_id": self.template["id"]},
        )

    def test_negative_control_a_missing_rotation_template_is_refused(self):
        self.api.call(
            "DELETE", f"/project/{self.project_id}/templates/{self.template['id']}"
        )
        self.assertEqual(self.rotation_schedules(), [])
        with self.assertRaisesRegex(
            self.mod.ApiError, f"0 templates .* named {ROTATION}"
        ):
            self.mod.store_rotation_identity(self.api, WORKSPACES)


class ScriptedSemaphore(FakeSemaphore):
    """Args:
    error: as for ``FakeSemaphore``.
    statuses: the status each read of a started task answers, the last one
        repeated; a POST of a task stores it under the first.
    """

    def __init__(self, error, statuses):
        super().__init__(error)
        self.statuses = list(statuses)
        self.started = []

    def call(self, method, path, body=None):
        if method == "POST" and path.endswith("/tasks"):
            project_id = int(path.split("/")[2])
            task = self.add_task(project_id, body["template_id"], self.statuses[0])
            self.started.append((project_id, json.loads(json.dumps(body))))
            return {"id": task["id"], **body}
        answer = super().call(method, path, body)
        if method == "GET" and "/tasks/" in path and isinstance(answer, dict):
            answer["status"] = (
                self.statuses.pop(0) if len(self.statuses) > 1 else self.statuses[0]
            )
        return answer


class TestTheRotationRun(unittest.TestCase):
    def setUp(self):
        self.mod = load_project()
        self.sleeps = []

    def converged(self, statuses):
        api = ScriptedSemaphore(self.mod.ApiError, statuses)
        self.mod.converge(api, platform_spec(), lambda seconds: None)
        api.started.clear()
        return api

    def run_with(self, statuses, timeout=600):
        self.api = self.converged(statuses)
        self.project_id = self.api.project_id(WORKSPACES)
        self.template_id = self.api.templates(self.project_id)[ROTATION]["id"]
        return self.mod.run_store_rotation(
            self.api,
            {"project": WORKSPACES, "timeout": timeout},
            self.sleeps.append,
        )

    def test_one_run_of_the_rotation_template_is_started_and_awaited(self):
        result = self.run_with(["waiting", "running", "success"])
        self.assertEqual(
            self.api.started,
            [(self.project_id, {"template_id": self.template_id, "environment": "{}"})],
        )
        self.assertEqual(
            result,
            {
                "project_id": self.project_id,
                "template_id": self.template_id,
                "task_id": self.api.tasks[-1]["id"],
                "status": "success",
            },
        )
        self.assertEqual(len(self.sleeps), 2)

    def test_a_failed_run_names_its_task_and_status(self):
        with self.assertRaises(self.mod.ApiError) as caught:
            self.run_with(["running", "error"])
        task_id = self.api.tasks[-1]["id"]
        self.assertRegex(
            str(caught.exception), f"task {task_id} .* ended with status error"
        )
        self.assertEqual(len(self.api.started), 1)

    def test_an_unfinished_run_fails_once_the_timeout_passed(self):
        with self.assertRaises(self.mod.ApiError) as caught:
            self.run_with(["running"], timeout=60)
        task_id = self.api.tasks[-1]["id"]
        self.assertRegex(
            str(caught.exception),
            f"task {task_id} .* still unfinished with status running",
        )
        self.assertEqual(self.sleeps, [self.mod.ROTATION_RUN_DELAY] * 6)

    def test_the_command_line_prints_the_task_of_the_run(self):
        api = self.converged(["success"])
        stdout = io.StringIO()
        spec = {
            "url": "http://semaphore",
            "token": "t",
            "workspaces": {"project": WORKSPACES, "timeout": "600"},
        }
        with (
            mock.patch.object(self.mod, "Api", lambda url, token, opener: api),
            redirect_stdout(stdout),
        ):
            code = self.mod.main(
                [self.mod.ROTATION_RUN_COMMAND],
                io.StringIO(json.dumps(spec)),
                None,
                lambda s: None,
            )
        self.assertEqual(code, 0)
        printed = json.loads(stdout.getvalue())
        self.assertEqual(printed["status"], "success")
        self.assertEqual(printed["task_id"], api.tasks[-1]["id"])


if __name__ == "__main__":
    unittest.main()
