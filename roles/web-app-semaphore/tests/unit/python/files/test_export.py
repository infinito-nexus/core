from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import unittest.mock as mock
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Any

from tests.utils.openbao_stub import OpenBaoStub

from ._export_servers import load_task_module

WORKSPACE = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
OWNER = "11111111-2222-4333-8444-555555555555"
STRANGER = "99999999-8888-4777-8666-555555555555"
ORG = "o-1"
GROUP = "g-owner"
JWT = "task-jwt"
BAO_TOKEN = "s.export"
KEYCLOAK_RECIPIENT = "age1" + "q" * 58
PLANTED_RECIPIENT = "age1" + "p" * 58
VALUE = "tenant-secret-4711"
CLIENT_SECRET = "export-client-secret"
RELAY_PASSWORD = "relay-password-0815"
DAY_MS = 86_400_000
FAKE_KEEPASSXC = """
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
xml = Path(args[2])
entry = {"tool": "keepassxc-cli", "args": args, "stdin": sys.stdin.read(),
         "mode": xml.stat().st_mode & 0o777, "xml": xml.read_text()}
with open(os.environ["FAKE_EXPORT_LOG"], "a") as handle:
    handle.write(json.dumps(entry) + "\\n")
Path(args[3]).write_bytes(b"kdbx")
"""
FAKE_AGE = """
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
stdin = sys.stdin.read()
with open(os.environ["FAKE_EXPORT_LOG"], "a") as handle:
    handle.write(json.dumps({"tool": "age", "args": args, "stdin": stdin}) + "\\n")
Path(args[args.index("-o") + 1]).write_text("sealed")
"""


export = load_task_module("export")
task = load_task_module("export_task")


def membership(operation: str, age_days: float) -> dict[str, Any]:
    return {
        "resourceType": task.MEMBERSHIP_TYPE,
        "resourcePath": export.membership_path(ORG, GROUP, OWNER),
        "operationType": operation,
        "time": int(time.time() * 1000 - age_days * DAY_MS),
    }


class Keycloak:
    """
    Args:
        members: the direct members of the pinned group.
        attributes: the attributes of ``OWNER``.
        events: the admin events the realm keeps.
    """

    def __init__(
        self,
        members: list[str],
        attributes: dict[str, list[str]],
        events: list[dict[str, Any]],
    ) -> None:
        self.members = members
        self.attributes = attributes
        self.events = events
        self.uploads: list[bytes] = []

    def __call__(
        self, method: str, url: str, body: bytes | None, headers: Any
    ) -> tuple[int, bytes]:
        path = urllib.parse.urlsplit(url).path
        admin = "/admin/realms/infinito/"
        answers = {
            ("POST", "/realms/infinito/protocol/openid-connect/token"): {
                "access_token": "kc-token"
            },
            ("GET", f"{admin}organizations"): [{"id": ORG}],
            ("GET", f"{admin}organizations/{ORG}/groups/{GROUP}/members"): [
                {"id": member, "email": f"{member}@example.org"}
                for member in self.members
            ],
            ("GET", f"{admin}users/{OWNER}"): {
                "id": OWNER,
                "attributes": self.attributes,
            },
            ("GET", f"{admin}admin-events"): self.events,
        }
        if method == "PUT" and path == f"/exports/ws-{WORKSPACE}/42.tar":
            self.uploads.append(body or b"")
            return 200, b""
        if (method, path) not in answers:
            return 404, b"{}"
        return 200, json.dumps(answers[(method, path)]).encode()


class ExportCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.stub = OpenBaoStub(
            tokens={BAO_TOKEN: ["platform/export/", f"tenant/ws-{WORKSPACE}/"]},
            logins={(f"ws-{WORKSPACE}", JWT): BAO_TOKEN},
        )
        cls.addClassCleanup(cls.stub.close)

    def setUp(self) -> None:
        self.stub.kv.clear()
        self.stub.requests.clear()
        self.stub.login_count = 0
        self.stub.put(
            "platform/export/keycloak",
            {"client_id": "export", "client_secret": CLIENT_SECRET},
        )
        self.stub.put(f"platform/export/owners/ws-{WORKSPACE}", {"group": GROUP})
        self.stub.put("platform/export/s3", {"access_key": "AK", "secret_key": "SK"})
        self.stub.put(f"tenant/ws-{WORKSPACE}/db/app", {"password": VALUE})
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, source in (("keepassxc-cli", FAKE_KEEPASSXC), ("age", FAKE_AGE)):
            tool = bin_dir / name
            tool.write_text(f"#!{sys.executable}\n{source}", encoding="utf-8")
            tool.chmod(0o755)
        self.log = self.root / "tools.jsonl"
        patched = mock.patch.dict(
            os.environ,
            {
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "FAKE_EXPORT_LOG": str(self.log),
            },
        )
        patched.start()
        self.addCleanup(patched.stop)
        smtp = mock.patch.object(export.smtplib, "SMTP")
        self.smtp = smtp.start()
        self.addCleanup(smtp.stop)
        smtp_ssl = mock.patch.object(export.smtplib, "SMTP_SSL")
        self.smtp_ssl = smtp_ssl.start()
        self.addCleanup(smtp_ssl.stop)
        self.stub.put(
            "platform/export/mail",
            {"username": "no-reply@example.org", "password": RELAY_PASSWORD},
        )
        self.env = {
            "WORKSPACE": WORKSPACE,
            "EXPORT_FOR": OWNER,
            "SEMAPHORE_JWT": JWT,
            "SEMAPHORE_TASK_ID": "42",
            "BAO_ADDR": self.stub.addr,
            "BAO_CACERT": self.stub.cafile,
            "EXPORT_KEYCLOAK_URL": "https://auth.example.org",
            "EXPORT_KEYCLOAK_REALM": "infinito",
            "EXPORT_S3_ENDPOINT": "https://s3.example.org",
            "EXPORT_S3_REGION": "us-east-1",
            "EXPORT_MAIL_HOST": "mail.example.org",
            "EXPORT_MAIL_PORT": "587",
            "EXPORT_MAIL_FROM": "export@example.org",
            "EXPORT_MAIL_TLS": "false",
            "EXPORT_MAIL_AUTH": "false",
            "EXPORT_OWNER_MIN_AGE_DAYS": "7",
            "EXPORT_RECIPIENT": PLANTED_RECIPIENT,
            "AGE_RECIPIENT": PLANTED_RECIPIENT,
            "RECIPIENT": PLANTED_RECIPIENT,
        }

    def keycloak(self, **changes: Any) -> Keycloak:
        values = {
            "members": [OWNER],
            "attributes": {export.RECIPIENT_ATTRIBUTE: [KEYCLOAK_RECIPIENT]},
            "events": [membership("CREATE", 30)],
        }
        values.update(changes)
        return Keycloak(**values)

    def tools(self) -> list[dict[str, Any]]:
        if not self.log.exists():
            return []
        text = self.log.read_text()  # nocheck: cache-read tempdir
        return [json.loads(line) for line in text.splitlines()]

    def mails(self) -> list[str]:
        sent = self.smtp.return_value.__enter__.return_value.send_message
        return [call.args[0].get_content() for call in sent.call_args_list]

    def tenant_reads(self) -> list[str]:
        return [path for _, path, _ in self.stub.requests if path.startswith("tenant/")]


class TestExport(ExportCase):
    def test_a_refusal_reads_no_tenant_secret_and_tells_every_owner(self) -> None:
        cases = {
            "no direct member": self.keycloak(members=[STRANGER]),
            "no recipient": self.keycloak(attributes={}),
            "a planted recipient only": self.keycloak(
                attributes={"other": [KEYCLOAK_RECIPIENT]}
            ),
            "joined a minute ago": self.keycloak(
                events=[membership("CREATE", 1 / 1440)]
            ),
        }
        for name, keycloak in cases.items():
            with self.subTest(case=name):
                self.stub.requests.clear()
                self.smtp.reset_mock()
                workdir = self.root / name.replace(" ", "-")
                workdir.mkdir()
                with self.assertRaises(export.ExportRefusedError):
                    export.run(self.env, keycloak, workdir)
                self.assertEqual(self.tenant_reads(), [])
                self.assertEqual(self.tools(), [])
                self.assertEqual(keycloak.uploads, [])
                self.assertEqual(len(self.mails()), 1)
                self.assertIn("Refused:", self.mails()[0])

    def test_a_malformed_mail_flag_is_refused_before_any_request(self) -> None:
        for name in task.MAIL_FLAGS:
            with self.subTest(name=name):
                self.stub.requests.clear()
                workdir = self.root / f"malformed-{name}"
                workdir.mkdir()
                with self.assertRaisesRegex(export.ExportRefusedError, name):
                    export.run({**self.env, name: "yes"}, self.keycloak(), workdir)
                self.assertEqual(self.stub.requests, [])


GATE_CASES = (
    ("a young CREATE", [membership("CREATE", 1)], True),
    ("an old CREATE", [membership("CREATE", 30)], False),
    ("no event", [], False),
    (
        "a CREATE after a DELETE",
        [
            membership("CREATE", 60),
            membership("DELETE", 2),
            membership("CREATE", 1),
        ],
        True,
    ),
    ("an old DELETE last", [membership("CREATE", 60), membership("DELETE", 30)], False),
)


def gate_findings() -> list[str]:
    path = export.membership_path(ORG, GROUP, OWNER)
    now_ms = int(time.time() * 1000)
    shuffled = {name: list(reversed(events)) for name, events, _ in GATE_CASES}
    return [
        name
        for name, events, refused in GATE_CASES
        for ordering in (events, shuffled[name])
        if (export.age_refusal(ordering, path, now_ms, 7) is not None) != refused
    ]


class TestTheAgeGate(unittest.TestCase):
    def test_the_age_gate_reads_the_newest_membership_event(self) -> None:
        self.assertEqual(gate_findings(), [])

    def test_control_a_gate_that_reads_the_oldest_event_fails(self) -> None:
        def oldest(events: list[dict[str, Any]], path: str) -> Any:
            matching = [event for event in events if event["resourcePath"] == path]
            return min(matching, key=lambda event: event["time"], default=None)

        with mock.patch.object(task, "newest_membership", oldest):
            self.assertNotEqual(gate_findings(), [])

    def test_an_event_of_another_member_does_not_count(self) -> None:
        foreign = dict(membership("CREATE", 1), resourcePath="organizations/o-1/x")
        self.assertIsNone(
            export.age_refusal(
                [foreign],
                export.membership_path(ORG, GROUP, OWNER),
                int(time.time() * 1000),
                7,
            )
        )


PRESIGNED = "https://s3.example.invalid/ws/8.tar?X-Amz-Signature=planted-signature"


def failure_line(error: BaseException) -> str:
    stderr = io.StringIO()
    with (
        mock.patch.object(export, "run", side_effect=error),
        mock.patch.object(export, "task_opener"),
        mock.patch.object(sys, "stderr", stderr),
    ):
        status = export.main([])
    return f"{status} {stderr.getvalue().strip()}"


class TestTheFailureLine(unittest.TestCase):
    def test_a_denied_exec_names_its_errno_and_path(self) -> None:
        denied = PermissionError(13, "Permission denied", "keepassxc-cli")
        self.assertEqual(
            failure_line(denied),
            "1 export failed: PermissionError EACCES keepassxc-cli",
        )

    def test_a_failed_upload_never_prints_the_presigned_link(self) -> None:
        upload = urllib.error.HTTPError(PRESIGNED, 403, "Forbidden", {}, None)
        line = failure_line(upload)
        self.assertNotIn("planted-signature", line)
        self.assertEqual(line, "1 export failed: HTTPError")

    def test_an_error_without_a_path_keeps_its_type_only(self) -> None:
        self.assertEqual(
            failure_line(subprocess.CalledProcessError(1, ["age"])),
            "1 export failed: CalledProcessError",
        )


if __name__ == "__main__":
    unittest.main()
