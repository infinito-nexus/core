from __future__ import annotations

import importlib
import io
import json
import subprocess
import sys
import tarfile
import unittest
import unittest.mock as mock
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.serialization import Encoding

from tests.utils.connect_proxy import ConnectProxy, direct_dials, recorded_dials
from tests.utils.openbao_stub import make_ca
from utils.openbao_client import https_connection

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files.test_export"
)
_servers = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files._export_servers"
)
HttpsApp = _servers.HttpsApp
SmtpRelay = _servers.SmtpRelay
server_context = _servers.server_context
ExportCase = _unit.ExportCase
KEYCLOAK_RECIPIENT = _unit.KEYCLOAK_RECIPIENT
PLANTED_RECIPIENT = _unit.PLANTED_RECIPIENT
RELAY_PASSWORD = _unit.RELAY_PASSWORD
VALUE = _unit.VALUE
export = _unit.export
task = _unit.task


def argv_findings(tools: list[dict[str, Any]], workdir: Path) -> list[str]:
    """
    Args:
        tools: the calls the fake tools logged, as ``ExportCase.tools`` reads them.
        workdir: the directory ``build_archive`` worked in.

    Returns:
        Each tool whose arguments are anything but its file paths and the
        recipient, by name and never by an argument value.
    """
    expected = {
        "keepassxc-cli": [
            "import",
            "--set-password",
            str(workdir / "secrets.xml"),
            str(workdir / "secrets.kdbx"),
        ],
        "age": ["-r", KEYCLOAK_RECIPIENT, "-o", str(workdir / "passphrase.age")],
    }
    ran = sorted(entry["tool"] for entry in tools)
    if ran != sorted(expected):
        return [f"the tools that ran are {ran}"]
    return [
        f"{entry['tool']} takes other arguments than its paths and the recipient"
        for entry in tools
        if entry["args"] != expected[entry["tool"]]
    ]


class TestExport(ExportCase, unittest.TestCase):
    def test_export_sh_takes_the_recipient_from_keycloak_only(self) -> None:
        workdir = self.root / "task"
        workdir.mkdir()
        keycloak = self.keycloak()
        link = export.run(self.env, keycloak, workdir)
        age = [entry for entry in self.tools() if entry["tool"] == "age"]
        self.assertEqual(len(age), 1)
        self.assertEqual(age[0]["args"][:2], ["-r", KEYCLOAK_RECIPIENT])
        self.assertNotIn(PLANTED_RECIPIENT, json.dumps(self.tools()))
        self.assertIn("X-Amz-Signature=", link)
        self.assertIn("X-Amz-Expires=900", link)

    def test_the_archive_holds_the_database_and_the_sealed_passphrase(self) -> None:
        workdir = self.root / "task"
        workdir.mkdir()
        keycloak = self.keycloak()
        export.run(self.env, keycloak, workdir)
        with tarfile.open(fileobj=io.BytesIO(keycloak.uploads[0])) as tar:
            self.assertEqual(sorted(tar.getnames()), ["passphrase.age", "secrets.kdbx"])
        keepass, age = self.tools()
        passphrase = age["stdin"]
        self.assertEqual(len(passphrase), 64)
        self.assertEqual(keepass["stdin"], f"{passphrase}\n{passphrase}\n")
        self.assertEqual(keepass["mode"], 0o600)
        self.assertIn(VALUE, keepass["xml"])
        argv = json.dumps([keepass["args"], age["args"]])
        self.assertNotIn(passphrase, argv)
        self.assertNotIn(VALUE, argv)
        self.assertEqual(list(workdir.iterdir()), [])
        self.assertEqual(len(self.mails()), 1)

    def test_the_tools_take_only_paths_and_the_recipient_as_arguments(self) -> None:
        workdir = self.root / "argv"
        workdir.mkdir()
        export.run(self.env, self.keycloak(), workdir)
        self.assertEqual(argv_findings(self.tools(), workdir), [])

    def test_negative_control_a_passphrase_argument_is_found(self) -> None:
        workdir = self.root / "argv-planted"
        workdir.mkdir()
        real_run = subprocess.run

        def leaky(argv: list[str], **kwargs: Any) -> Any:
            if argv[0] == "age":
                argv = [*argv, kwargs["input"]]
            return real_run(argv, **kwargs)

        with mock.patch.object(export.subprocess, "run", leaky):
            export.run(self.env, self.keycloak(), workdir)
        self.assertEqual(
            argv_findings(self.tools(), workdir),
            ["age takes other arguments than its paths and the recipient"],
        )

    def test_the_relay_transport_follows_the_platform_mail_settings(self) -> None:
        cases = {
            ("false", "false"): (self.smtp, self.smtp_ssl, False),
            ("false", "true"): (self.smtp, self.smtp_ssl, True),
            ("true", "false"): (self.smtp_ssl, self.smtp, False),
            ("true", "true"): (self.smtp_ssl, self.smtp, True),
        }
        for (tls, auth), (used, unused, logs_in) in cases.items():
            with self.subTest(tls=tls, auth=auth):
                self.smtp.reset_mock()
                self.smtp_ssl.reset_mock()
                workdir = self.root / f"tls-{tls}-auth-{auth}"
                workdir.mkdir()
                env = {**self.env, "EXPORT_MAIL_TLS": tls, "EXPORT_MAIL_AUTH": auth}
                export.run(env, self.keycloak(), workdir)
                session = used.return_value.__enter__.return_value
                self.assertEqual(unused.call_count, 0)
                self.assertEqual(session.starttls.call_count, 0)
                self.assertEqual(session.send_message.call_count, 1)
                self.assertEqual(
                    session.login.call_args_list,
                    [mock.call("no-reply@example.org", RELAY_PASSWORD)]
                    if logs_in
                    else [],
                )
                if tls == "true":
                    self.assertIn("context", used.call_args.kwargs)


class TestTheXmlLifetime(ExportCase, unittest.TestCase):
    def xml_findings(self, name: str, failing: bool) -> list[str]:
        """
        Args:
            name: the task directory below the scratch root.
            failing: whether ``keepassxc-cli`` exits non-zero.

        Returns:
            How ``secrets.xml`` outlives its import in ``build_archive``: the
            import ran without it, ``age`` ran beside it, or it is left behind.
        """
        workdir = self.root / name
        workdir.mkdir()
        xml = workdir / "secrets.xml"
        seen: list[tuple[str, bool]] = []
        real_run = subprocess.run

        def run(argv: list[str], **kwargs: Any) -> Any:
            seen.append((argv[0], xml.exists()))
            if failing and argv[0] == "keepassxc-cli":
                argv = [sys.executable, "-c", "raise SystemExit(1)"]
            return real_run(argv, **kwargs)

        entries = {"db/app": {"password": VALUE}}
        with mock.patch.object(export.subprocess, "run", run):
            if failing:
                with self.assertRaises(subprocess.CalledProcessError):
                    export.build_archive(entries, KEYCLOAK_RECIPIENT, workdir)
            else:
                export.build_archive(entries, KEYCLOAK_RECIPIENT, workdir)
        findings: list[str] = []
        if seen[:1] != [("keepassxc-cli", True)]:
            findings.append("the import ran without the xml")
        if ("age", True) in seen:
            findings.append("age ran beside the xml")
        if xml.exists():
            findings.append("the xml outlives build_archive")
        return findings

    def test_the_xml_is_gone_before_age_runs(self) -> None:
        self.assertEqual(self.xml_findings("sealed", failing=False), [])

    def test_a_failed_import_leaves_no_xml(self) -> None:
        self.assertEqual(self.xml_findings("failed", failing=True), [])

    def test_negative_control_a_kept_xml_is_found(self) -> None:
        real_unlink = export.Path.unlink

        def keep_xml(path: Path, **kwargs: Any) -> None:
            if path.name != "secrets.xml":
                real_unlink(path, **kwargs)

        with mock.patch.object(export.Path, "unlink", keep_xml):
            sealed = self.xml_findings("kept-sealed", failing=False)
            failed = self.xml_findings("kept-failed", failing=True)
        self.assertEqual(
            sealed, ["age ran beside the xml", "the xml outlives build_archive"]
        )
        self.assertEqual(failed, ["the xml outlives build_archive"])


class TestExportBehindTheEgressProxy(ExportCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        ca_key, ca_cert = make_ca("export test CA")
        self.bundle = self.root / "bundle.pem"
        self.bundle.write_bytes(
            Path(self.stub.cafile).read_bytes()  # nocheck: cache-read tempdir
            + ca_cert.public_bytes(Encoding.PEM)
        )
        context = server_context(self.root, ca_key, ca_cert)
        self.kc = self.keycloak()
        self.web = HttpsApp(self.kc, context)
        self.addCleanup(self.web.close)
        self.relays = {"false": SmtpRelay(None), "true": SmtpRelay(context)}
        for relay in self.relays.values():
            self.addCleanup(relay.close)
        self.proxy = ConnectProxy()
        self.addCleanup(self.proxy.close)
        self.bao_target = self.stub.addr.removeprefix("https://")

    def export_env(self, tls: str, proxy: str | None) -> dict[str, str]:
        env = {
            **self.env,
            "BAO_CACERT": str(self.bundle),
            "EXPORT_KEYCLOAK_URL": f"https://{self.web.target}",
            "EXPORT_S3_ENDPOINT": f"https://{self.web.target}",
            "EXPORT_MAIL_HOST": "127.0.0.1",
            "EXPORT_MAIL_PORT": str(self.relays[tls].port),
            "EXPORT_MAIL_TLS": tls,
        }
        if proxy:
            env[task.PROXY_ENV] = proxy
        return env

    def run_export(self, env: dict[str, str], name: str) -> tuple[str, list[str]]:
        """
        Args:
            env: see ``export_env``.
            name: the task directory below the scratch root.

        Returns:
            The link and every dial of the run, with the opener ``main`` builds.
        """
        workdir = self.root / name
        workdir.mkdir()
        opener = export.task_opener(env)
        with recorded_dials() as dials:
            link = export.run(env, opener, workdir)
        return link, dials

    def test_openbao_keycloak_s3_and_the_relay_go_through_the_tunnel(self) -> None:
        for tls, relay in self.relays.items():
            with self.subTest(tls=tls):
                self.proxy.targets.clear()
                self.kc.uploads.clear()
                env = self.export_env(tls, self.proxy.address)
                link, dials = self.run_export(env, f"proxied-{tls}")
                self.assertIn("X-Amz-Signature=", link)
                self.assertEqual(direct_dials(dials, self.proxy.address), [])
                self.assertEqual(
                    set(self.proxy.targets),
                    {self.bao_target, self.web.target, relay.target},
                )
                self.assertEqual(len(self.kc.uploads), 1)
                self.assertEqual(len(relay.messages), 1)
                self.assertIn("An export of the workspace secrets", relay.messages[0])
                self.assertEqual(self.smtp.call_count + self.smtp_ssl.call_count, 0)
        self.assertTrue(self.tenant_reads())

    def test_without_the_proxy_every_connection_is_direct(self) -> None:
        env = self.export_env("false", None)
        link, dials = self.run_export(env, "direct")
        self.assertIn("X-Amz-Signature=", link)
        self.assertEqual(self.proxy.targets, [])
        self.assertEqual(set(dials), {self.bao_target, self.web.target})
        self.assertEqual(
            self.smtp.call_args.args, ("127.0.0.1", self.relays["false"].port)
        )
        self.assertEqual(self.relays["false"].messages, [])

    def test_negative_control_a_direct_https_request_beside_the_proxy_is_found(
        self,
    ) -> None:
        def direct(host, port, context, timeout, proxy=None):
            return https_connection(host, port, context, timeout)

        env = self.export_env("false", self.proxy.address)
        with mock.patch.object(task, "https_connection", direct):
            _, dials = self.run_export(env, "planted-https")
        self.assertNotIn(self.web.target, self.proxy.targets)
        self.assertEqual(
            set(direct_dials(dials, self.proxy.address)), {self.web.target}
        )

    def test_negative_control_a_direct_relay_session_beside_the_proxy_is_found(
        self,
    ) -> None:
        plain = task.TunneledSMTP.__mro__[1]

        def direct(proxy, host, port, context):
            return plain(host, port)

        env = self.export_env("false", self.proxy.address)
        with mock.patch.object(task, "TunneledSMTP", direct):
            _, dials = self.run_export(env, "planted-smtp")
        self.assertNotIn(self.relays["false"].target, self.proxy.targets)
        self.assertEqual(
            direct_dials(dials, self.proxy.address), [self.relays["false"].target]
        )


if __name__ == "__main__":
    unittest.main()
