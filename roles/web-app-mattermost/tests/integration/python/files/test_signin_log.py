from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from ansible.plugins.loader import filter_loader
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from tests.utils.templating import as_lookup, bind_any
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.docker.image.toolchain import instructions
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

filter_loader.add_directory(str(PROJECT_ROOT / "plugins" / "filter"))

ROLE = PROJECT_ROOT / "roles" / "web-app-mattermost"
FORWARDED = PROJECT_ROOT / "roles/sys-svc-proxy/templates/headers/forwarded.conf.j2"
BASE_IMAGE_TOOLS = ("bash", "env")
LONGEST_LINE = 16 * 1024
ATOMIC_WRITE = 4096
LEVELS = {
    "audit-api": 100,
    "audit-content": 101,
    "audit-permissions": 102,
    "audit-cli": 103,
}
SERVER = Path(__file__).parent / "fixtures/_audit_server.py"
CHECKED_ID = "8s5k3f1xobnwpx7gqh3mi5t1ae"


def environment() -> dict[str, str]:
    """
    Returns:
        The variables ``env.j2`` hands to the container in swarm mode.
    """
    env = Environment(
        loader=DictLoader(
            {
                "env.j2": read_text(str(ROLE / "templates" / "env.j2")),
                "roles/sys-svc-container/templates/env.j2": "",
            }
        ),
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(
        {
            plugin.ansible_name.rpartition(".")[2]: plugin.j2_function
            for plugin in filter_loader.all()
        }
    )
    answers = {
        "bind_any": as_lookup(bind_any(False)("web-app-mattermost")),
        "email": SimpleNamespace(enabled=False),
    }
    env.globals["lookup"] = lambda name, *terms: answers.get(name, False)
    services = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
    text = env.get_template("env.j2").render(
        MATTERMOST_SETTINGS={},
        container_port=8065,
        MATTERMOST_DATABASE_DSN="postgres://unused",
        MATTERMOST_OIDC_ENABLED=False,
        MATTERMOST_MCP_ENABLED=False,
        MATTERMOST_LOGIN_REGISTRATION=False,
        MATTERMOST_DB_MAX_OPEN=20,
        MATTERMOST_DB_MAX_IDLE=10,
        MATTERMOST_AUDIT_TARGETS=load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))[
            "MATTERMOST_AUDIT_TARGETS"
        ],
        MATTERMOST_SIGNIN_LOG_FIELD_LIMIT=services["mattermost"]["signin_log"][
            "field_limit"
        ],
        application_id="web-app-mattermost",
        DEPLOYMENT_MODE="swarm",
        service_provider={"legal": {}},
    )
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def staged() -> dict[str, Path]:
    """
    Returns:
        The role file behind each name in the build context.
    """
    tasks = load_yaml_any(str(ROLE / "tasks" / "00_core.yml"))
    return {
        Path(item).name: ROLE / "files" / item
        for task in tasks
        if "stack_host_copy" in task
        for item in task["loop"]
    }


class Image:
    """What the Dockerfile puts into the image, laid out below a folder.

    Args:
        root: an empty folder.
    """

    def __init__(self, root: Path) -> None:
        self.tools = root / "tools"
        self.tools.mkdir()
        self.files: dict[str, str] = {}
        steps = instructions(read_text(str(ROLE / "files" / "Dockerfile")))
        for step in steps:
            if step.keyword == "COPY":
                name, target = step.args.split()[-2:]
                self.files[target] = str(staged()[name])
            if step.keyword == "ENTRYPOINT":
                self.entrypoint = [
                    self.files.get(word, word) for word in json.loads(step.args)
                ]
        words = " ".join(step.args for step in steps if step.keyword == "RUN").split()
        for tool in {*BASE_IMAGE_TOOLS, *words}:
            found = shutil.which(tool) if tool.isalnum() else None
            if found:
                (self.tools / tool).symlink_to(found)

    def run(self, records: list, **variables: str) -> subprocess.CompletedProcess:
        """
        Args:
            records: pairs of an audit level and an audit record.
            variables: variables that replace the ones of the env file.
        """
        return subprocess.run(
            ["bash", *self.entrypoint, sys.executable, str(SERVER)],
            input=json.dumps(records).encode(),
            env={**environment(), "PATH": str(self.tools), **variables},
            capture_output=True,
            timeout=30,
            check=False,
        )


def record(event: str, **parts) -> list:
    """
    Args:
        event: the event name.
        parts: ``status``, ``address``, ``user_id``, ``given``, ``before``,
            ``after``, ``meta``, ``error`` and ``level``, each with a default.
    """
    return [
        LEVELS[parts.get("level", "audit-api")],
        {
            "timestamp": "2026-12-25 10:00:00.000 Z",
            "level": "audit-api",
            "msg": "",
            "event_name": event,
            "status": parts.get("status", "success"),
            "actor": {
                "user_id": parts.get("user_id", ""),
                "session_id": "SESSION-ID",
                "client": "CLIENT" * 10000,
                "ip_address": parts.get("address", "203.0.113.7"),
                "x_forwarded_for": "\u00ff" * 9000,
            },
            "event": {
                "parameters": parts.get("given", {}),
                "prior_state": parts.get("before", {}),
                "resulting_state": parts.get("after", {}),
                "object_type": "",
            },
            "meta": {"api_path": "/api/v4/x?token=QUERY", **parts.get("meta", {})},
            "error": parts.get("error", {}),
        },
    ]


def failed(name: str) -> list:
    """
    Args:
        name: what the visitor typed into the name field.
    """
    return record(
        "login",
        status="fail",
        given={"login_id": name, "device_id": "DEVICE"},
        error={
            "description": f"checkUserPassword: Invalid, user_id={CHECKED_ID}, wrong",
            "status_code": 401,
        },
    )


class TestSigninLog(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.image = Image(self.root)

    def lines(self, *records: list) -> list[bytes]:
        """
        Args:
            records: what the server audits.
        """
        done = self.image.run(list(records))
        self.assertEqual((0, b""), (done.returncode, done.stderr))
        return [line for line in done.stdout.split(b"\n") if line.startswith(b"{")]

    def only(self, *records: list) -> dict[str, str]:
        """
        Args:
            records: what the server audits, one of them a sign-in.
        """
        [line] = self.lines(*records)
        return json.loads(line)

    def test_a_wrong_password_names_the_address_and_the_account(self) -> None:
        self.assertEqual(
            {
                "event": "login",
                "status": "fail",
                "address": "203.0.113.7",
                "account": "alice@example.org",
                "target": CHECKED_ID,
                "code": "401",
            },
            self.only(failed("alice@example.org")),
        )

    def test_an_unknown_account_is_named_as_it_was_typed(self) -> None:
        found = self.only(
            record(
                "login",
                status="fail",
                given={"login_id": "nobody"},
                error={"description": "GetUserForLogin: Unknown", "status_code": 400},
            )
        )
        self.assertEqual("nobody", found["account"])
        self.assertNotIn("target", found)

    def test_no_record_is_lost_to_a_rotation(self) -> None:
        self.assertEqual(150, len(self.lines(*[failed("alice")] * 150)))

    def test_an_administrator_is_known_by_the_role(self) -> None:
        found = self.only(
            record(
                "login",
                user_id="idofroot",
                given={"login_id": "root"},
                after={"username": "root", "roles": "system_admin system_user"},
            )
        )
        self.assertEqual(
            ("root", "system_admin system_user"), (found["account"], found["role"])
        )

    def test_a_sign_in_names_who_got_in_and_not_the_typed_name(self) -> None:
        found = self.only(
            record(
                "login",
                user_id="idofbob",
                given={"login_id": "root"},
                after={"username": "bob", "roles": "system_user"},
            )
        )
        self.assertEqual("bob", found["account"])

    def test_administration_names_who_did_it_and_to_whom(self) -> None:
        bob = {"id": "idofbob", "username": "bob", "roles": "system_user"}
        cases = {
            "createUser": record("createUser", user_id="idofroot", given={"user": bob}),
            "updateUserRoles": record(
                "updateUserRoles",
                user_id="idofroot",
                given={"user_id": "idofbob", "roles": "system_admin"},
                after={**bob, "roles": "system_admin"},
            ),
            "deleteUser": record("deleteUser", user_id="idofroot", before=bob),
            "patchRole": record(
                "patchRole", user_id="idofroot", before={"name": "bob"}
            ),
        }
        for event, sent in cases.items():
            with self.subTest(event=event):
                found = self.only(sent)
                self.assertEqual(
                    (event, "idofroot", "bob"),
                    (found["event"], found["account"], found["target"]),
                )

    def test_a_refused_permission_is_logged(self) -> None:
        found = self.only(
            record(
                "updateUserRoles",
                level="audit-permissions",
                status="fail",
                user_id="idofbob",
                given={"user_id": "idofbob", "roles": "system_admin"},
                error={"status_code": 403},
            )
        )
        self.assertEqual(
            ("fail", "idofbob", "system_admin", "403"),
            (found["status"], found["account"], found["role"], found["code"]),
        )

    def test_a_token_or_a_client_secret_names_its_owner(self) -> None:
        cases = {
            "getAccessToken": {"meta": {"client_id": "app"}},
            "rejectExpiredUserAccessToken": {
                "meta": {"user_id": "app"},
                "level": "audit-cli",
            },
        }
        for event, parts in cases.items():
            with self.subTest(event=event):
                self.assertEqual("app", self.only(record(event, **parts))["account"])

    def test_what_a_visitor_types_stays_one_short_line(self) -> None:
        names = {
            "line break": 'x\n{"event":"login"}\r\n',
            "quotes": '"},"account":"root',
            "long": "x" * 20000,
            "long and wide": "\U0001f600" * 20000,
            "not UTF-8": "\ufffd" * 9000,
        }
        for case, name in names.items():
            with self.subTest(case=case):
                [line] = self.lines(failed(name))
                account = json.loads(line)["account"]
                self.assertTrue(line.isascii())
                self.assertTrue(name.startswith(account))
                self.assertLess(len(line), ATOMIC_WRITE)

    def test_a_line_with_every_field_full_stays_below_the_limit(self) -> None:
        wide = "\U0001f600" * 20000
        [line] = self.lines(
            record(
                "login",
                status=wide,
                address=wide,
                given={"login_id": wide, "roles": wide, "user_id": wide},
                error={"description": wide, "status_code": wide},
            )
        )
        self.assertLess(len(line), LONGEST_LINE)

    def test_no_secret_reaches_the_output(self) -> None:
        secrets = {"token": "TOKEN", "password": "PASSWORD", "invite_id": "INVITE"}
        done = self.image.run(
            [
                record(event, given={**secrets, "device_id": "DEVICE"}, meta=secrets)
                for event in ("login", "createUser", "resetPassword", "getAccessToken")
            ]
        )
        for word in (*secrets.values(), "SESSION", "CLIENT", "DEVICE", "QUERY"):
            with self.subTest(word=word):
                self.assertNotIn(word.encode(), done.stdout + done.stderr)

    def test_messages_and_files_stay_out(self) -> None:
        found = self.only(
            record("createPost", given={"message": "CHAT"}, level="audit-content"),
            record("uploadFile", given={"name": "FILE"}),
            failed("alice"),
        )
        self.assertEqual("login", found["event"])

    def test_a_record_that_breaks_the_filter_costs_only_its_own_line(self) -> None:
        done = self.image.run([record("login", given="no object"), failed("alice")])
        self.assertIn(b'"account":"alice"', done.stdout)
        self.assertIn(b"signed in", done.stdout)

    def test_a_filter_that_dies_never_stops_a_sign_in(self) -> None:
        dying = self.image.tools / "jq"
        dying.unlink()
        dying.symlink_to(shutil.which("true"))
        done = self.image.run([failed("alice"), failed("alice")])
        self.assertEqual(0, done.returncode)
        self.assertIn(b"signed in", done.stdout)

    def test_a_wrong_limit_stops_the_start_loudly(self) -> None:
        done = self.image.run([failed("alice")], SIGNIN_LOG_FIELD_LIMIT="many")
        self.assertNotEqual(0, done.returncode)
        self.assertNotIn(b"signed in", done.stdout)

    def test_the_address_comes_from_a_header_the_proxy_overwrites(self) -> None:
        trusted = environment()["MM_SERVICESETTINGS_TRUSTEDPROXYIPHEADER"]
        written = dict(
            re.findall(
                r"^proxy_set_header (\S+) (\S+);$",
                read_text(str(FORWARDED)),
                re.MULTILINE,
            )
        )
        self.assertEqual("$remote_addr", written[trusted])


if __name__ == "__main__":
    unittest.main()
