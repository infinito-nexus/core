import contextlib
import imaplib
import importlib.util
import io
import json
import os
import smtplib
import ssl
import unittest
import unittest.mock as mock
import urllib.error

from . import PROJECT_ROOT


def _load_module():
    path = PROJECT_ROOT / "roles/web-app-stalwart/files/test/probe/stalwart.py"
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

    def _send(self, smtp, smtps=None, password=""):
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(_M.smtplib, "SMTP", smtp),
            mock.patch.object(_M.smtplib, "SMTP_SSL", smtps or mock.Mock()),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            _M.send("a@example.org", "b@example.org", "subject", password)
        return out.getvalue(), err.getvalue()

    def test_send_without_password_stays_unauthenticated_on_25(self):
        smtp, smtps = mock.MagicMock(), mock.MagicMock()
        self._send(smtp, smtps)
        smtp.assert_called_once_with(_M.HOST, _M.SMTP_PORT, timeout=_M.TIMEOUT)
        smtps.assert_not_called()
        smtp.return_value.__enter__.return_value.login.assert_not_called()

    def test_send_with_password_submits_authenticated_on_465(self):
        smtp, smtps = mock.MagicMock(), mock.MagicMock()
        self._send(smtp, smtps, password="secret")
        smtp.assert_not_called()
        self.assertEqual(smtps.call_args.args, (_M.HOST, _M.SMTPS_PORT))
        client = smtps.return_value.__enter__.return_value
        client.login.assert_called_once_with("a@example.org", "secret")
        client.send_message.assert_called_once()
        self.assertEqual(
            client.send_message.call_args.kwargs,
            {"from_addr": "a@example.org", "to_addrs": ["b@example.org"]},
        )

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


_ROUTING_ENV = {
    "MAIL_DOMAIN": "example.org",
    "ADMIN_EMAIL": "platformadmin@example.org",
    "NO_REPLY_EMAIL": "no-reply@example.org",
    "NO_REPLY_SMTP_PASSWORD": "bot-secret",
    "STALWART_ALIASES_JSON": json.dumps(
        [
            {
                "address": "postmaster@example.org",
                "local": True,
                "destinations": ["administrator@example.org"],
            }
        ]
    ),
    "STALWART_FORWARDS_JSON": json.dumps(
        [
            {
                "address": "platformadmin@example.org",
                "destinations": ["administrator@example.org"],
            }
        ]
    ),
}


class TestRouting(unittest.TestCase):
    def _routing(self):
        send = mock.Mock()
        with (
            mock.patch.dict(os.environ, _ROUTING_ENV, clear=True),
            mock.patch.object(_M, "send", send),
            mock.patch.object(_M, "wait_for", return_value=True),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            result = _M.routing()
        return result, send

    def test_alias_cases_send_unauthenticated_as_the_admin(self):
        result, send = self._routing()
        self.assertEqual(result, 0)
        alias = [c for c in send.call_args_list if "infinito-alias-" in c.args[2]]
        self.assertEqual(len(alias), 1)
        self.assertEqual(
            alias[0].args[:2],
            ("platformadmin@example.org", "postmaster@example.org"),
        )
        self.assertEqual(alias[0].args[3], "")

    def test_forward_cases_submit_authenticated_as_no_reply(self):
        _, send = self._routing()
        forward = [c for c in send.call_args_list if "infinito-forward-" in c.args[2]]
        self.assertEqual(len(forward), 1)
        self.assertEqual(
            forward[0].args[:2],
            ("no-reply@example.org", "platformadmin@example.org"),
        )
        self.assertEqual(forward[0].args[3], "bot-secret")

    def test_forward_without_submission_credentials_fails_loudly(self):
        env = {k: v for k, v in _ROUTING_ENV.items() if k != "NO_REPLY_SMTP_PASSWORD"}
        with (
            mock.patch.dict(os.environ, env, clear=True),
            mock.patch.object(_M, "send", mock.Mock()),
            self.assertRaisesRegex(SystemExit, "missing NO_REPLY_SMTP_PASSWORD"),
        ):
            _M.routing()


if __name__ == "__main__":
    unittest.main()
