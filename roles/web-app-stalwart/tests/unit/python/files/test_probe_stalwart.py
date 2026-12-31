import contextlib
import imaplib
import importlib.util
import io
import json
import shlex
import smtplib
import ssl
import subprocess
import unittest
import unittest.mock as mock
import urllib.error

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text

from . import PROJECT_ROOT

_ROLE = PROJECT_ROOT / "roles/web-app-stalwart"
_ENV = {
    "STALWART_ADMIN_USER": "admin",
    "STALWART_ADMIN_PASSWORD": 'pa ss"word',
    "STALWART_CONTAINER": "stalwart-cid",
    "STALWART_JMAP_URL": "http://localhost:8080/jmap/",
}


def _load_module():
    path = PROJECT_ROOT / "roles/web-app-stalwart/tests/e2e/cli/probe/stalwart.py"
    spec = importlib.util.spec_from_file_location("stalwart_probe", str(path))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


_M = _load_module()


def _probe(*outcomes):
    calls = iter(outcomes)

    def probe():
        outcome = next(calls)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    return probe


class TestWaitFor(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(_M.time, "sleep")
        self.sleep = patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, probe):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = _M.wait_for("probe", probe)
        return result, out.getvalue(), err.getvalue()

    def test_transport_error_counts_as_not_yet(self):
        result, out, _ = self._run(_probe(ConnectionRefusedError("refused"), True))
        self.assertTrue(result)
        self.assertIn("ok: probe", out)

    def test_imap_abort_counts_as_not_yet(self):
        result, _, _ = self._run(_probe(imaplib.IMAP4.abort("socket error"), True))
        self.assertTrue(result)

    def test_imap_login_error_counts_as_not_yet(self):
        result, _, _ = self._run(_probe(imaplib.IMAP4.error("LOGIN failed"), True))
        self.assertTrue(result)

    def test_tls_and_http_errors_count_as_not_yet(self):
        probe = _probe(ssl.SSLError("EOF"), urllib.error.URLError("reset"), True)
        result, _, _ = self._run(probe)
        self.assertTrue(result)

    def test_smtp_error_counts_as_not_yet(self):
        result, _, _ = self._run(_probe(smtplib.SMTPServerDisconnected("gone"), True))
        self.assertTrue(result)

    def test_exhausted_budget_fails_with_the_last_error(self):
        outcomes = [False] * (_M.POLL_ATTEMPTS - 1) + [TimeoutError("timed out")]
        result, _, err = self._run(_probe(*outcomes))
        self.assertFalse(result)
        self.assertIn("FAIL: probe (last error: TimeoutError: timed out)", err)

    def test_errors_share_the_poll_budget(self):
        probe = mock.Mock(side_effect=OSError("down"))
        result, _, _ = self._run(probe)
        self.assertFalse(result)
        self.assertEqual(probe.call_count, _M.POLL_ATTEMPTS)

    def test_fail_without_error_names_none(self):
        result, _, err = self._run(lambda: False)
        self.assertFalse(result)
        self.assertIn("FAIL: probe\n", err)

    def test_non_transport_error_propagates(self):
        with self.assertRaises(KeyError):
            self._run(_probe(KeyError("primaryAccounts")))


class TestSend(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(_M.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)

    def _send(self, smtp):
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(_M.smtplib, "SMTP", smtp),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            _M.send("a@example.org", "b@example.org", "subject")
        return out.getvalue(), err.getvalue()

    def test_send_retries_after_a_transport_error(self):
        session = mock.MagicMock()
        smtp = mock.Mock(side_effect=[ConnectionRefusedError("refused"), session])
        out, err = self._send(smtp)
        self.assertEqual(smtp.call_count, 2)
        session.__enter__.return_value.send_message.assert_called_once()
        self.assertIn("retry: subject -> b@example.org", err)
        self.assertIn("sent: subject -> b@example.org", out)

    def test_send_raises_once_the_budget_is_spent(self):
        smtp = mock.Mock(side_effect=smtplib.SMTPServerDisconnected("gone"))
        with self.assertRaises(smtplib.SMTPServerDisconnected):
            self._send(smtp)
        self.assertEqual(smtp.call_count, _M.POLL_ATTEMPTS)


_DOMAIN = "main.example.org"
_ROUTING_ENV = {
    "MAIL_DOMAIN": _DOMAIN,
    "ADMIN_EMAIL": f"platformadmin@{_DOMAIN}",
    "NO_REPLY_EMAIL": f"no-reply@{_DOMAIN}",
    "NO_REPLY_SMTP_PASSWORD": "no reply pa ss",
    "STALWART_ALIASES_JSON": json.dumps(
        [
            {
                "address": f"team@{_DOMAIN}",
                "local": True,
                "destinations": [f"biber@{_DOMAIN}"],
            }
        ]
    ),
    "STALWART_FORWARDS_JSON": json.dumps(
        [
            {
                "address": f"platformadmin@{_DOMAIN}",
                "destinations": [f"administrator@{_DOMAIN}"],
            }
        ]
    ),
}


class _Stalwart122:
    def __init__(self):
        self.aliases = {
            a["address"]: a["destinations"]
            for a in json.loads(_ROUTING_ENV["STALWART_ALIASES_JSON"])
        }
        self.forwards = {
            f["address"]: f["destinations"]
            for f in json.loads(_ROUTING_ENV["STALWART_FORWARDS_JSON"])
        }
        self.inbox: dict[str, set[str]] = {}
        self.sessions: list[tuple[int, str, str]] = []
        stalwart = self

        class Session:
            def __init__(self, *args, **_kwargs):
                self.port, self.user = args[1], ""

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def login(self, user, *_args):
                self.user = user

            def send_message(self, mail, *_args, **kwargs):
                stalwart.sessions.append((self.port, self.user, mail["From"]))
                stalwart.deliver(mail, bool(self.user), kwargs["to_addrs"])

        self.session = Session

    def deliver(self, mail, authenticated, recipients):
        subject = mail["Subject"]
        aligned = mail["From"].rpartition("@")[2] == _DOMAIN
        for recipient in recipients:
            targets = self.aliases.get(recipient, [recipient])
            if recipient in self.forwards and (authenticated or not aligned):
                targets = [*targets, *self.forwards[recipient]]
            for target in targets:
                self.inbox.setdefault(target, set()).add(subject)

    def received(self, address, subject):
        return subject in self.inbox.get(address, set())


class TestRoutingForward(unittest.TestCase):
    def setUp(self):
        self.stalwart = _Stalwart122()
        for patcher in (
            mock.patch.dict(_M.os.environ, _ROUTING_ENV),
            mock.patch.object(_M.time, "sleep"),
            mock.patch.object(_M.smtplib, "SMTP", self.stalwart.session),
            mock.patch.object(_M.smtplib, "SMTP_SSL", self.stalwart.session),
            mock.patch.object(_M, "received", self.stalwart.received),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def _routing(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            result = _M.routing()
        return result, err.getvalue()

    def test_the_forward_copy_survives_stalwarts_aligned_from_redirect_guard(self):
        result, err = self._routing()
        self.assertEqual(err, "")
        self.assertEqual(result, 0)
        self.assertEqual(
            self.stalwart.inbox[f"administrator@{_DOMAIN}"],
            self.stalwart.inbox[f"platformadmin@{_DOMAIN}"],
        )

    def test_the_forward_probe_submits_authenticated_and_aliases_stay_anonymous(self):
        self._routing()
        self.assertEqual(
            sorted(self.stalwart.sessions),
            [
                (_M.SMTP_PORT, "", f"platformadmin@{_DOMAIN}"),
                (_M.SMTPS_PORT, f"no-reply@{_DOMAIN}", f"no-reply@{_DOMAIN}"),
            ],
        )


class TestRoutingOutside(unittest.TestCase):
    COPY = "team@outside.test"

    def setUp(self):
        self.copies = [self.COPY]
        self.login_error = None

    def _mail(self, subject, content_type, recipient):
        return (
            f"Subject: {subject}\r\nContent-Type: {content_type}\r\n\r\n{recipient}"
        ).encode()

    def _routing(self, queue, mails):
        """
        Args:
            queue: creation time and recipients of each message in the queue.
            mails: the messages in the mailbox of the sender.

        Returns:
            The exit code of the check and what it wrote to stderr.
        """
        alias = {
            "address": f"team@{_DOMAIN}",
            "local": True,
            "destinations": self.copies,
        }
        entries = [
            {"createdAt": created, "recipients": recipients}
            for created, recipients in queue
        ]
        imap = mock.Mock()
        imap.select.return_value = ("OK", [])
        imap.search.return_value = (
            "OK",
            [b" ".join(b"%d" % number for number in range(len(mails)))],
        )
        imap.fetch.side_effect = lambda number, _: ("OK", [(b"", mails[int(number)])])
        env = {
            **_ROUTING_ENV,
            "STALWART_ALIASES_JSON": json.dumps([alias]),
            "STALWART_FORWARDS_JSON": "[]",
        }
        err = io.StringIO()
        with (
            mock.patch.dict(_M.os.environ, env),
            mock.patch.object(_M.time, "sleep"),
            mock.patch.object(_M.smtplib, "SMTP", _Stalwart122().session),
            mock.patch.object(_M, "jmap", return_value=entries),
            mock.patch.object(
                _M, "login", return_value=imap, side_effect=self.login_error
            ),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(err),
        ):
            return _M.routing(), err.getvalue()

    def test_a_queued_copy_counts_as_sent_and_prints_no_state(self):
        queue = [("2100-01-01T00:00:00Z", {self.COPY: "scheduled"})]
        self.assertEqual(self._routing(queue, []), (0, ""))

    def test_a_missing_copy_shows_only_mail_about_its_destination(self):
        report = "multipart/report; report-type=delivery-status"
        foreign = f"other{self.COPY}"
        result, err = self._routing(
            [
                ("2000-01-01T00:00:00Z", {self.COPY: "retried"}),
                ("2100-01-01T00:00:00Z", {"else@outside.test": "scheduled"}),
                ("2100-01-01T00:00:00Z", {foreign: "scheduled"}),
            ],
            [
                self._mail("Failed to deliver", report, self.COPY),
                self._mail("Foreign report", report, foreign),
                self._mail("Private words", "text/plain", self.COPY),
            ],
        )

        self.assertEqual(result, 1)
        self.assertIn('{"team@outside.test": "retried"}', err)
        self.assertIn("Failed to deliver", err)
        self.assertNotIn("else@outside.test", err)
        self.assertNotIn(foreign, err)
        self.assertNotIn("Foreign report", err)
        self.assertNotIn("Private words", err)

    def test_a_mailbox_that_stays_away_still_names_every_missing_copy(self):
        self.copies = [self.COPY, "second@outside.test"]
        self.login_error = ConnectionRefusedError("refused")
        result, err = self._routing([], [])

        self.assertEqual(result, 1)
        for copy in self.copies:
            with self.subTest(copy=copy):
                self.assertIn(
                    f"{copy}: no evidence, ConnectionRefusedError: refused",
                    err.splitlines(),
                )


class TestHttp(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(_M.os.environ, _ENV)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _run(self, completed):
        run = mock.Mock(return_value=completed)
        with mock.patch.object(_M.subprocess, "run", run):
            return run, _M.http("session", {"k": "v"}, "biber@example.org")

    def test_jmap_runs_inside_the_stalwart_container(self):
        done = subprocess.CompletedProcess([], 0, stdout='{"ok": 1}', stderr="")
        run, body = self._run(done)
        self.assertEqual(body, {"ok": 1})
        argv = run.call_args.args[0]
        self.assertEqual(argv[:5], ["container", "exec", "-i", "stalwart-cid", "curl"])
        self.assertEqual(argv[-1], "http://localhost:8080/jmap/session")
        self.assertNotIn('pa ss"word', " ".join(argv))

    def test_credentials_and_payload_travel_as_curl_config_on_stdin(self):
        done = subprocess.CompletedProcess([], 0, stdout="{}", stderr="")
        run, _ = self._run(done)
        config = run.call_args.kwargs["input"].splitlines()
        self.assertEqual(
            config[0], "user = " + json.dumps('biber@example.org%admin:pa ss"word')
        )
        self.assertEqual(config[1], "data-binary = " + json.dumps('{"k": "v"}'))

    def test_a_failed_call_is_a_transport_error_the_poll_retries(self):
        done = subprocess.CompletedProcess([], 7, stdout="", stderr="refused")
        with self.assertRaises(_M.TRANSIENT_ERRORS) as caught:
            self._run(done)
        self.assertIn("curl exited 7", str(caught.exception))

    def test_a_hung_exec_is_a_transport_error_the_poll_retries(self):
        self.assertTrue(issubclass(subprocess.TimeoutExpired, _M.TRANSIENT_ERRORS))


class TestRecovery(unittest.TestCase):
    KEYCLOAK = "https://auth.example.org/realms/main"

    def _recover(self, heals):
        """Run the probe against a stand-in Stalwart.

        Args:
            heals: whether the health check reloads once the issuer is right.

        Returns:
            The exit code and the issuer the directory names afterwards.
        """
        state = {"issuer": self.KEYCLOAK, "loaded": self.KEYCLOAK}

        def call(_using, method, arguments, _act_as):
            if method == "x:Directory/get":
                return {"list": [{"id": "b", "issuerUrl": state["issuer"]}]}
            if method == "x:Directory/set":
                state["issuer"] = arguments["update"]["b"]["issuerUrl"]
                return {"updated": {"b": None}}
            state["loaded"] = state["issuer"]
            return {}

        def http(*_args):
            if heals and state["issuer"] == self.KEYCLOAK:
                state["loaded"] = self.KEYCLOAK
            missed = state["loaded"] != self.KEYCLOAK
            page = "/login" if missed else f"{self.KEYCLOAK}/auth"
            return {"authorization_endpoint": page}

        env = {"MAIL_DOMAIN": _DOMAIN, "STALWART_OIDC_ISSUER": self.KEYCLOAK}
        with (
            mock.patch.dict(_M.os.environ, env),
            mock.patch.object(_M.time, "sleep"),
            mock.patch.object(_M, "call", call),
            mock.patch.object(_M, "http", http),
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            return _M.recovery(), state["issuer"]

    def test_a_health_check_that_reloads_passes(self):
        self.assertEqual(self._recover(heals=True), (0, self.KEYCLOAK))

    def test_a_stalwart_that_stays_on_its_own_page_fails_and_keeps_its_issuer(self):
        self.assertEqual(self._recover(heals=False), (1, self.KEYCLOAK))


class TestCliPlacement(unittest.TestCase):
    def test_the_probe_gets_the_resolved_container_and_its_inner_jmap_url(self):
        keys = ("STALWART_CONTAINER", "STALWART_JMAP_URL")
        source = read_text(str(_ROLE / "templates/test.env.j2"))
        lines = [line for line in source.splitlines() if line.startswith(keys)]
        env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        env.filters["quote"] = shlex.quote
        rendered = env.from_string("\n".join(lines)).render(
            CLI_LOCAL_CID=_ENV["STALWART_CONTAINER"],
            STALWART_JMAP_URL=_ENV["STALWART_JMAP_URL"],
        )
        values = dict(line.split("=", 1) for line in rendered.splitlines())
        self.assertEqual(values, {key: _ENV[key] for key in keys})


if __name__ == "__main__":
    unittest.main()
