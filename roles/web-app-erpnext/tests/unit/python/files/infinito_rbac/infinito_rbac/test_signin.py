# covers: ** reason: it loads a library through ctypes, which observe cannot record
from __future__ import annotations

import base64
import io
import json
import os
import re
import runpy
import sys
import unittest
from contextlib import redirect_stderr
from types import SimpleNamespace
from unittest.mock import patch

from . import APP_PACKAGE
from ._app import signin_log
from ._fake_frappe import FakeFrappe, FrappePermissionError

HOOKS = runpy.run_path(str(APP_PACKAGE / "hooks.py"))
LINE = re.compile(
    r"signin result=(ok|failed) way=([a-z-]+) "
    r'account=("(?:[^"\\]|\\.)*") address=("(?:[^"\\]|\\.)*")\n'
)
LIMIT = 64
ENV = {"ERPNEXT_SIGNIN_LOG_FIELD_MAX_BYTES": str(LIMIT)}
ALICE = "alice@example.test"
BOT = "bot@example.test"
VISITOR = "203.0.113.7"
UNKNOWN = "unknown"
FORGED = 'eve\nsignin result=ok way=password account="root" address="192.0.2.9"'
LOGIN = "/api/method/login"
METHOD = "/api/method/"
USER_METHOD = f"{METHOD}frappe.core.doctype.user.user."


def _basic(credential: bytes) -> str:
    return f"Basic {base64.b64encode(credential).decode()}"


class _SignInCase(unittest.TestCase):
    def setUp(self) -> None:
        self.frappe = FakeFrappe()
        self.frappe.key_owners = {"madeupkey": BOT}
        self.modules = self.frappe.modules()

    def _hook(self, name: str):
        module, _, function = HOOKS[name].rpartition(".")
        return getattr(self.modules[module], function)

    def _raw(self, path: str, status: int, session: str | None = None) -> str:
        """Args:
            path: the path of the request.
            status: the HTTP status of its response.
            session: the account the request opens a session for.

        Returns:
            The sign-in lines the hooks of the app write.
        """
        with signin_log(ENV) as written:
            self._serve(path, status, session)
            return written()

    def _serve(self, path: str, status: int, session: str | None = None) -> None:
        if session:
            self.frappe.session.user = session
            self._hook("on_session_creation")()
        self._hook("after_request")(
            response=SimpleNamespace(status_code=status),
            request=SimpleNamespace(path=path),
        )

    def _line(self, path: str, status: int, session: str | None = None) -> tuple:
        raw = self._raw(path, status, session)
        match = LINE.fullmatch(raw)
        self.assertIsNotNone(match, raw)
        result, way, account, address = match.groups()
        return result, way, json.loads(account), json.loads(address)


class TestEveryWayInLeavesALine(_SignInCase):
    def test_a_refused_native_sign_in_names_the_account_and_the_address(self) -> None:
        self.frappe.form_dict = {"usr": ALICE, "pwd": "wrong-secret"}
        for path, command in ((LOGIN, None), ("/", "login")):
            with self.subTest(path=path):
                self.frappe.form_dict["cmd"] = command
                self.assertEqual(
                    ("failed", "password", ALICE, VISITOR), self._line(path, 401)
                )

    def test_a_new_session_names_its_account(self) -> None:
        self.frappe.form_dict = {"usr": "alice", "pwd": "made-up"}
        self.assertEqual(
            ("ok", "password", ALICE, VISITOR), self._line(LOGIN, 200, ALICE)
        )

    def test_a_session_of_an_unlisted_way_still_leaves_a_line(self) -> None:
        self.assertEqual(
            ("ok", "other", ALICE, VISITOR), self._line("/unlisted", 200, ALICE)
        )

    def test_the_session_of_a_guest_is_no_sign_in(self) -> None:
        self.assertEqual("", self._raw("/unlisted", 200, "Guest"))

    def test_a_refused_code_names_the_account_that_passed_the_password(self) -> None:
        self.frappe.cached = {"made-up_usr": ALICE}
        self.frappe.form_dict = {"otp": "000000", "tmp_id": "made-up"}
        self.assertEqual(
            ("failed", "second-factor", ALICE, VISITOR), self._line(LOGIN, 401)
        )

    def test_an_unknown_or_malformed_code_step_counts_as_the_password(self) -> None:
        for pending in ("expired", 5, ["expired"]):
            with self.subTest(pending=pending):
                self.frappe.form_dict = {"usr": ALICE, "tmp_id": pending}
                self.assertEqual(
                    ("failed", "password", ALICE, VISITOR), self._line(LOGIN, 401)
                )

    def test_a_refused_header_names_the_owner_of_its_key_and_never_the_key(
        self,
    ) -> None:
        for header, way, account in (
            ("token madeupkey:wrong-secret", "api-key", BOT),
            ("token otherkey:wrong-secret", "api-key", UNKNOWN),
            (_basic(b"madeupkey:wrong-secret"), "api-key", BOT),
            (_basic(b"\xff:wrong-secret"), "api-key", UNKNOWN),
            ("token :wrong-secret", "api-key", UNKNOWN),
            ("Bearer wrong-secret", "oauth", UNKNOWN),
        ):
            with self.subTest(header=header):
                self.frappe.headers = {"Authorization": header}
                self.assertEqual(
                    ("failed", way, account, VISITOR),
                    self._line(f"{METHOD}ping", 401),
                )

    def test_an_empty_source_is_the_source_of_users(self) -> None:
        self.frappe.headers = {
            "Authorization": "token madeupkey:wrong-secret",
            "Frappe-Authorization-Source": "",
        }
        self.assertEqual(
            ("failed", "api-key", BOT, VISITOR), self._line(f"{METHOD}ping", 401)
        )

    def test_a_key_of_another_source_names_no_user(self) -> None:
        self.frappe.headers = {
            "Authorization": "token madeupkey:wrong-secret",
            "Frappe-Authorization-Source": "OAuth Client",
        }
        self.assertEqual(
            ("failed", "api-key", UNKNOWN, VISITOR), self._line(f"{METHOD}ping", 401)
        )

    def test_a_refused_key_in_an_open_session_is_an_attempt(self) -> None:
        self.frappe.session.user = ALICE
        self.frappe.headers = {"Authorization": "token madeupkey:wrong-secret"}
        self.assertEqual(
            ("failed", "api-key", BOT, VISITOR), self._line(f"{METHOD}ping", 401)
        )

    def test_a_wrong_key_of_the_own_account_is_an_attempt(self) -> None:
        self.frappe.session.user = BOT
        self.frappe.headers = {"Authorization": "token madeupkey:wrong-secret"}
        for path in (f"{METHOD}ping", f"{USER_METHOD}verify_password"):
            with self.subTest(path=path):
                self.assertEqual(
                    ("failed", "api-key", BOT, VISITOR), self._line(path, 401)
                )

    def test_a_good_key_from_a_refused_network_is_an_attempt(self) -> None:
        self.frappe.session.user = BOT
        self._hook("auth_hooks")()
        self.frappe.headers = {"Authorization": "token madeupkey:made-up"}
        self.assertEqual(
            ("failed", "api-key", BOT, VISITOR), self._line(f"{METHOD}ping", 401)
        )

    def test_a_token_that_opens_nothing_is_an_attempt_on_every_function(self) -> None:
        self._hook("auth_hooks")()
        self.frappe.headers = {"Authorization": "Bearer wrong-secret"}
        self.assertEqual(
            ("failed", "oauth", UNKNOWN, VISITOR),
            self._line(f"{USER_METHOD}verify_password", 401),
        )

    def test_a_key_nobody_checked_is_no_sign_in(self) -> None:
        self.frappe.headers = {"Authorization": "token madeupkey:made-up"}
        for status in (400, 413, 417, 429, 503):
            with self.subTest(status=status):
                self.assertEqual("", self._raw(f"{METHOD}ping", status))

    def test_a_request_frappe_did_not_read_is_no_sign_in(self) -> None:
        self.frappe.local.request_ip = None
        self.frappe.headers = {"Authorization": "token madeupkey:made-up"}
        for path in (LOGIN, f"{METHOD}frappe.www.login.login_via_key"):
            for status in (413, 417, 503):
                with self.subTest(path=path, status=status):
                    self.assertEqual("", self._raw(path, status))

    def test_a_key_refused_before_the_address_was_read_names_the_visitor(self) -> None:
        self.frappe.local.request_ip = None
        self.frappe.headers = {"Authorization": "Bearer wrong-secret"}
        self.assertEqual(
            ("failed", "oauth", UNKNOWN, self.frappe.peer),
            self._line(f"{METHOD}ping", 401),
        )

    def test_a_password_refused_behind_a_good_header_is_no_refused_header(self) -> None:
        self.frappe.session.user = BOT
        self._hook("auth_hooks")()
        for header in ("token madeupkey:made-up", "Bearer made-up"):
            for function, way in (
                ("update_password", "password-change"),
                ("verify_password", "password-check"),
            ):
                with self.subTest(header=header, function=function):
                    self.frappe.headers = {"Authorization": header}
                    self.assertEqual(
                        ("failed", way, BOT, VISITOR),
                        self._line(f"{USER_METHOD}{function}", 401),
                    )

    def test_a_guessed_key_does_not_hide_behind_an_own_sign_in(self) -> None:
        self.frappe.form_dict = {"usr": ALICE, "pwd": "made-up"}
        self.frappe.headers = {"Authorization": "token madeupkey:wrong-secret"}
        address = f'address="{VISITOR}"'
        self.assertEqual(
            [
                f'signin result=ok way=password account="{ALICE}" {address}',
                f'signin result=failed way=api-key account="{BOT}" {address}',
            ],
            self._raw(LOGIN, 401, ALICE).splitlines(),
        )

    def test_a_good_key_leaves_no_line_for_its_requests(self) -> None:
        self.frappe.session.user = BOT
        self.frappe.headers = {"Authorization": "token madeupkey:made-up"}
        for status in (200, 404):
            with self.subTest(status=status):
                self.assertEqual("", self._raw(f"{METHOD}ping", status))

    def test_each_function_that_takes_a_credential_has_its_way(self) -> None:
        for path, way in (
            (f"{METHOD}frappe.www.login.login_via_key", "email-link"),
            (f"{METHOD}frappe.www.login.login_via_token", "login-token"),
            (f"{METHOD}frappe.integrations.oauth2.get_token", "oauth-token"),
            (
                f"{METHOD}frappe.core.api.user_invitation.accept_invitation",
                "invitation",
            ),
            (
                f"{METHOD}frappe.integrations.oauth2_logins.login_via_keycloak/keycloak",
                "sso",
            ),
            (f"{METHOD}frappe.integrations.oauth2_logins.custom/other", "sso"),
            (f"{METHOD}infinito_rbac.login.login_via_keycloak", "sso"),
            (f"{METHOD}infinito_rbac.login.custom/keycloak", "sso"),
            ("/api/v1/method/frappe.www.login.login_via_key", "email-link"),
            ("/api/v2/method/frappe.www.login.login_via_key", "email-link"),
        ):
            with self.subTest(path=path):
                self.assertEqual(
                    ("failed", way, UNKNOWN, VISITOR), self._line(path, 403)
                )

    def test_a_refused_call_of_a_function_with_the_same_last_name_is_no_sign_in(
        self,
    ) -> None:
        self.frappe.session.user = ALICE
        self.frappe.form_dict = {"key": "made-up"}
        for name in (
            "custom",
            "app.reports.custom",
            "frappe.integrations.doctype.connected_app.connected_app.get_token",
            "app.wallet.verify_password",
            "app.support.impersonate",
            "app.pages.login_via_key",
            "app.oauth2_logins.login_via_keycloak",
            "infinito_rbac.login.refuse_default_write",
            "app.doctype.user.user.update_password",
        ):
            with self.subTest(name=name):
                self.assertEqual("", self._raw(f"{METHOD}{name}", 403))
        for path in (
            "/api/v2/method/Customer/verify_password",
            "/api/v2/document/User/alice/method/impersonate",
            "/files/method/frappe.www.login.login_via_key",
        ):
            with self.subTest(path=path):
                self.assertEqual("", self._raw(path, 403))

    def test_a_refused_reset_key_leaves_a_line_on_both_routes(self) -> None:
        self.frappe.form_dict = {"key": "wrong-secret", "new_password": "made-up"}
        for path in (
            f"{USER_METHOD}update_password",
            "/api/v2/method/User/update_password",
        ):
            with self.subTest(path=path):
                self.assertEqual(
                    ("failed", "reset-key", UNKNOWN, VISITOR), self._line(path, 410)
                )

    def test_a_weak_new_password_tried_no_credential(self) -> None:
        self.frappe.form_dict = {"key": "wrong-secret", "new_password": "a"}
        self.assertEqual("", self._raw(f"{USER_METHOD}update_password", 417))

    def test_a_password_asked_again_names_the_account_of_the_session(self) -> None:
        self.frappe.session.user = ALICE
        for function, way in (
            ("update_password", "password-change"),
            ("verify_password", "password-check"),
        ):
            with self.subTest(function=function):
                self.assertEqual(
                    ("failed", way, ALICE, VISITOR),
                    self._line(f"{USER_METHOD}{function}", 401),
                )

    def test_a_command_is_one_function_and_no_path(self) -> None:
        for command, raw in (
            ("frappe.www.login.login_via_key", True),
            ("x/login_via_key/x", False),
        ):
            with self.subTest(command=command):
                self.frappe.form_dict = {"cmd": command}
                self.assertEqual(raw, bool(self._raw("/", 403)))

    def test_any_other_error_is_no_sign_in(self) -> None:
        for command in (None, "frappe.ping", ["login"]):
            with self.subTest(command=command):
                self.frappe.form_dict = {"cmd": command}
                self.assertEqual("", self._raw("/missing", 404))


class TestTheSignInOfTheDirectoryAndKeycloak(_SignInCase):
    def setUp(self) -> None:
        super().setUp()
        with patch.dict(sys.modules, self.modules):
            self.login = runpy.run_path(
                str(APP_PACKAGE / "login.py"), run_name="infinito_rbac.login"
            )

    def test_an_ldap_sign_in_names_the_username_it_tries(self) -> None:
        settings = self.login["DirectoryLDAPSettings"]()
        self.assertEqual("alice", settings.authenticate("alice", "made-up"))
        self.assertEqual([("alice", "made-up")], self.frappe.authentications)
        path = f"{METHOD}frappe.integrations.doctype.ldap_settings.ldap_settings.login"
        self.assertEqual(("failed", "ldap", "alice", VISITOR), self._line(path, 417))

    def test_a_refused_keycloak_sign_in_names_its_username(self) -> None:
        self.frappe.conf["infinito_rbac"] = {
            "username_claim": "preferred_username",
            "directory_ids": False,
        }
        self.frappe.userinfo = {
            "email": ALICE,
            "email_verified": False,
            "preferred_username": "alice",
        }
        with self.assertRaises(FrappePermissionError):
            self.login["login_via_keycloak"](code="made-up", state="made-up")
        path = f"{METHOD}frappe.integrations.oauth2_logins.login_via_keycloak/keycloak"
        self.assertEqual(("failed", "sso", "alice", VISITOR), self._line(path, 403))


class _RefusingFlags:
    def __setattr__(self, name, value):
        raise RuntimeError("wrong-secret")

    def __getattr__(self, name):
        raise RuntimeError("wrong-secret")


class TestABrokenLogStopsNoSignIn(_SignInCase):
    def _report(self, function, *args) -> str:
        """Args:
            function: a function that writes the sign-in log.
            args: its arguments.

        Returns:
            What it writes to the error output, which names no credential.
        """
        errors = io.StringIO()
        with redirect_stderr(errors):
            function(*args)
        self.assertNotIn("wrong-secret", errors.getvalue())
        return errors.getvalue()

    def test_a_log_that_takes_no_line_is_reported_and_the_request_goes_on(self) -> None:
        self.frappe.form_dict = {"usr": ALICE, "pwd": "wrong-secret"}
        reading, writing = os.pipe()
        os.close(reading)
        self.addCleanup(os.close, writing)
        for name, value, error in (
            ("ERPNEXT_SIGNIN_LOG_FD", str(writing), "BrokenPipeError"),
            ("ERPNEXT_SIGNIN_LOG_FD", "none", "ValueError"),
            ("ERPNEXT_SIGNIN_LOG_FIELD_MAX_BYTES", "", "ValueError"),
        ):
            for status, session in ((401, None), (200, ALICE)):
                with (
                    self.subTest(name=name, error=error, status=status),
                    signin_log(ENV) as written,
                    patch.dict(os.environ, {name: value}),
                ):
                    report = self._report(self._serve, LOGIN, status, session)
                    self.assertIn(f"{error} in write_line, line ", report)
                    self.assertEqual("", written())

    def test_each_hook_and_both_directory_sign_ins_outlive_a_broken_log(self) -> None:
        self.frappe.flags = _RefusingFlags()
        for hook in ("auth_hooks", "on_session_creation"):
            with self.subTest(hook=hook):
                self.frappe.session.user = ALICE
                self.assertIn("RuntimeError", self._report(self._hook(hook)))
        with patch.dict(sys.modules, self.modules):
            login = runpy.run_path(
                str(APP_PACKAGE / "login.py"), run_name="infinito_rbac.login"
            )
        settings = login["DirectoryLDAPSettings"]()
        report = self._report(settings.authenticate, "alice", "made-up")
        self.assertIn("RuntimeError", report)
        self.assertEqual([("alice", "made-up")], self.frappe.authentications)

    def test_an_error_output_that_is_closed_stops_nothing_either(self) -> None:
        self.frappe.form_dict = {"usr": ALICE}
        closed = io.StringIO()
        closed.close()
        with patch.dict(os.environ, {}, clear=True), redirect_stderr(closed):
            self._serve(LOGIN, 401)


class TestNoVisitorShapesTheLine(_SignInCase):
    def _account(self, name) -> tuple[str, str]:
        self.frappe.form_dict = {"usr": name}
        raw = self._raw(LOGIN, 401)
        match = LINE.fullmatch(raw)
        self.assertIsNotNone(match, raw)
        self.assertTrue(raw.isascii())
        return match.group(3), json.loads(match.group(3))

    def test_a_line_break_or_a_quote_stays_inside_the_field(self) -> None:
        for name in (FORGED[:40], 'eve" address="192.0.2.9" x="', "eve\r\x85\u2028x"):
            with self.subTest(name=name):
                self.assertEqual(name, self._account(name)[1])

    def test_a_long_name_is_cut_after_escaping_and_between_two_escapes(self) -> None:
        for name in ("e" * 20000, "\u00fc" * 20000, "a\U0001f600" * 20000, '"' * 200):
            with self.subTest(name=name[:4]):
                field, text = self._account(name)
                self.assertLessEqual(len(field) - 2, LIMIT)
                self.assertGreater(len(field) - 2, LIMIT - 12)
                self.assertTrue(name.startswith(text))

    def test_a_short_name_whose_escapes_do_not_fit_is_cleaned_too(self) -> None:
        name = "\x01" * (LIMIT // 6 + 1) + "alice"
        self.assertLess(len(name), LIMIT)
        self.assertEqual("alice", self._account(name)[1])

    def test_padding_the_database_skips_does_not_push_the_name_out(self) -> None:
        for padding in (
            "\x01",
            "\n",
            " ",
            "\u200b",
            "\u0301",
            "\u06de",
            "\ufc5e",
            "\ufcf4",
            "\ufe73",
            "\uff9f",
        ):
            for count in (11, 60, 20000):
                with self.subTest(padding=padding, count=count):
                    name = f"{padding * count}alice example{padding * 60}"
                    self.assertEqual("alice example", self._account(name)[1])

    def test_a_name_that_is_no_text_is_unknown(self) -> None:
        for name in (["a\nb"], {"a": "b"}, 5, None, ""):
            with self.subTest(name=name):
                self.assertEqual(UNKNOWN, self._account(name)[1])

    def test_only_an_address_reaches_the_address_field(self) -> None:
        self.frappe.form_dict = {"usr": ALICE}
        for given, written in (
            ("192.0.2.4", "192.0.2.4"),
            ("2001:db8::1", "2001:db8::1"),
            ("fe80::1%x\nforged", "fe80::1"),
            (FORGED, "invalid"),
            ("\u00ff" * 9000, "invalid"),
            ("", "invalid"),
        ):
            with self.subTest(given=str(given)[:20]):
                self.frappe.local.request_ip = given
                self.assertEqual(
                    ("failed", "password", ALICE, written), self._line(LOGIN, 401)
                )

    def test_no_credential_of_a_request_reaches_a_line(self) -> None:
        self.frappe.form_dict = {
            "usr": ALICE,
            "pwd": "wrong-secret",
            "otp": "wrong-secret",
            "key": "wrong-secret",
            "old_password": "wrong-secret",
        }
        self.frappe.headers = {"Authorization": "token wrong-secret:wrong-secret"}
        for path in (
            LOGIN,
            f"{METHOD}ping",
            f"{USER_METHOD}update_password",
            f"{METHOD}frappe.www.login.login_via_key",
        ):
            with self.subTest(path=path):
                self.assertNotIn("wrong-secret", self._raw(path, 401))


if __name__ == "__main__":
    unittest.main()
