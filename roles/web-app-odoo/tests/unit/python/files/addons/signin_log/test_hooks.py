from __future__ import annotations

import re
import unittest
from functools import partial
from unittest.mock import patch

from jinja2 import (
    ChoiceLoader,
    DictLoader,
    Environment,
    FileSystemLoader,
    Undefined,
    select_autoescape,
)

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from ._fake_odoo import (
    KNOWN_USER_ID,
    AccessDeniedError,
    MissingError,
    UnauthorizedError,
    loaded,
    serve,
)

TRACEBACK_LINES = 12
ENVIRONMENT = {
    "ODOO_SIGNIN_LOG_LINE_MAX_BYTES": "400",
    "ODOO_SIGNIN_LOG_TRACEBACK_MAX_LINES": str(TRACEBACK_LINES),
}
ADDRESS = "203.0.113.9"
SECRET = "made-up-secret"
ROLE = PROJECT_ROOT / "roles/web-app-odoo"
SHARED_ENV = "roles/sys-svc-container/templates/env.j2"
DOCKER_SPLIT_BYTES = 16384


def _environment() -> dict[str, str]:
    """
    Returns:
        the container environment with the caps the role ships.
    """
    services = load_yaml(ROLE / ROLE_FILE_META_SERVICES)
    environment = Environment(
        loader=ChoiceLoader(
            [DictLoader({SHARED_ENV: ""}), FileSystemLoader(str(PROJECT_ROOT))]
        ),
        undefined=Undefined,
        autoescape=select_autoescape(default_for_string=False),
        trim_blocks=True,
    )
    environment.filters["bool"] = bool
    environment.filters["dotenv_quote"] = str
    text = environment.get_template("roles/web-app-odoo/templates/env.j2").render(
        **{
            f"ODOO_SIGNIN_LOG_{name.upper()}": value
            for name, value in services["odoo"]["signin_log"].items()
        }
    )
    return dict(line.split("=", 1) for line in text.splitlines() if "=" in line)


def raising(*_args, **_kwargs):
    raise RuntimeError(SECRET)


class TestRefusedSignIns(unittest.TestCase):
    def setUp(self):
        context = loaded(ENVIRONMENT)
        self.odoo = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def attempt(self, action, address: str) -> tuple[object, list[str]]:
        raised = serve(self.odoo, address, action)
        lines = [
            line.partition("hooks: ")[2]
            for line in self.odoo.output.getvalue().splitlines()
        ]
        return raised, lines

    def check_refused(self, action, error: type[Exception], way: str, account: str):
        raised, lines = self.attempt(action, ADDRESS)
        self.assertIsInstance(raised, error, "the refusal must reach the visitor")
        self.assertEqual(
            lines,
            [f'signin result=failed way={way} account="{account}" address="{ADDRESS}"'],
        )

    def check_silent(self, action):
        raised, lines = self.attempt(action, ADDRESS)
        self.assertIsNone(raised)
        self.assertEqual(lines, [])

    def test_a_wrong_password_for_a_user_id_names_the_login(self):
        users = self.odoo.users()
        self.check_refused(
            lambda: users._check_uid_passwd(KNOWN_USER_ID, SECRET),
            AccessDeniedError,
            "rpc",
            "alice",
        )

    def test_a_user_id_nobody_has_is_named_by_its_number(self):
        users = self.odoo.users()
        users.refusal = MissingError
        self.check_refused(
            lambda: users._check_uid_passwd(99, SECRET), MissingError, "rpc", "#99"
        )

    def test_an_accepted_password_for_a_user_id_stays_silent(self):
        users = self.odoo.users()
        users.refusal = None
        self.check_silent(lambda: users._check_uid_passwd(KNOWN_USER_ID, SECRET))

    def test_an_unknown_passkey_leaves_a_line_beside_a_filled_login_field(self):
        users = self.odoo.users()
        for field in ({}, {"login": "mallory"}):
            with self.subTest(field=field):
                self.odoo.output.seek(0)
                self.odoo.output.truncate()
                sent = {"type": "webauthn", "webauthn_response": "made-up", **field}
                self.check_refused(
                    partial(users.authenticate, sent, {}),
                    AccessDeniedError,
                    "passkey",
                    "unknown",
                )

    def test_a_refusal_odoo_names_itself_adds_no_second_line(self):
        users = self.odoo.users()
        for sent in (
            {"type": "password", "login": "alice"},
            {"type": "webauthn", "webauthn_response": "known", "login": "alice"},
        ):
            with self.subTest(sent=sent):
                raised, lines = self.attempt(
                    partial(users.authenticate, sent, {}), ADDRESS
                )
                self.assertIsInstance(raised, AccessDeniedError)
                self.assertEqual(lines, [])

    def test_a_login_that_is_no_text_is_refused_before_its_password_is_checked(self):
        for login in (["x" * 400, "alice"], {"alice": 1}, 7, None):
            with self.subTest(login=login):
                users = self.odoo.users()
                self.odoo.output.seek(0)
                self.odoo.output.truncate()
                sent = {"type": "password", "login": login, "password": SECRET}
                self.check_refused(
                    partial(users.authenticate, sent, {}),
                    AccessDeniedError,
                    "password",
                    "unknown",
                )
                self.assertEqual((), users.asked)

    def test_a_flood_of_line_breaks_does_not_become_a_flood_of_lines(self):
        def flood():
            raise ValueError("\n" * 5000)

        def answer():
            try:
                flood()
            except ValueError:
                self.odoo.logger.exception("refused")

        self.attempt(answer, ADDRESS)
        lines = self.odoo.output.getvalue().splitlines()
        self.assertEqual(1 + TRACEBACK_LINES, len(lines))

    def test_an_accepted_passkey_names_its_owner_and_not_the_login_field(self):
        users = self.odoo.users()
        users.refusal = None
        sent = {"type": "webauthn", "webauthn_response": "known", "login": "mallory"}
        self.check_silent(partial(users.authenticate, sent, {}))
        self.assertEqual("alice", sent["login"])

    def test_a_wrong_api_key_leaves_a_line_without_the_key(self):
        self.odoo.request.httprequest.headers["Authorization"] = f"Bearer {SECRET}"
        self.check_refused(
            self.odoo.http._auth_method_bearer, UnauthorizedError, "api-key", "unknown"
        )

    def test_a_request_without_an_api_key_is_no_attempt(self):
        for headers in ({}, {"Authorization": f"Basic {SECRET}"}):
            self.odoo.request.httprequest.headers = headers
            with self.subTest(headers=list(headers)):
                raised, lines = self.attempt(
                    self.odoo.http._auth_method_bearer, ADDRESS
                )
                self.assertIsInstance(raised, UnauthorizedError)
                self.assertEqual(lines, [])

    def test_a_wrong_master_password_leaves_a_line(self):
        self.check_refused(
            lambda: self.odoo.db.check_super(SECRET),
            AccessDeniedError,
            "master-password",
            "master",
        )

    def test_the_right_master_password_stays_silent(self):
        self.check_silent(lambda: self.odoo.db.check_super("right"))

    def test_a_parameter_odoo_adds_later_reaches_odoo(self):
        users = self.odoo.users()
        users.refusal = self.odoo.http.refusal = None
        sent = {"type": "password", "login": "alice", "password": SECRET}
        for call in (
            partial(users._check_uid_passwd, KNOWN_USER_ID, SECRET),
            partial(users._check_uid_passwd, uid=KNOWN_USER_ID, passwd=SECRET),
            partial(users.authenticate, sent, {}),
            partial(users.authenticate, credential=sent, user_agent_env={}),
            self.odoo.http._auth_method_bearer,
            partial(self.odoo.db.check_super, "right"),
            partial(self.odoo.db.check_super, passwd="right"),
            partial(self.odoo.application(None), {"REMOTE_ADDR": ADDRESS}, None),
        ):
            with self.subTest(call=call):
                self.assertEqual("new", call(later="new"))
        self.assertEqual("", self.odoo.output.getvalue())

    def test_a_refusal_named_by_keyword_leaves_the_same_line(self):
        users = self.odoo.users()
        self.check_refused(
            partial(users._check_uid_passwd, passwd=SECRET, uid=KNOWN_USER_ID),
            AccessDeniedError,
            "rpc",
            "alice",
        )

    def test_a_logger_that_raises_changes_no_answer(self):
        users = self.odoo.users()
        self.odoo.request.httprequest.headers["Authorization"] = f"Bearer {SECRET}"
        passkey = {"type": "webauthn", "webauthn_response": "made-up"}
        nameless = {"type": "password", "login": None, "password": SECRET}
        refusals = {
            partial(users._check_uid_passwd, KNOWN_USER_ID, SECRET): AccessDeniedError,
            partial(users.authenticate, passkey, {}): AccessDeniedError,
            partial(users.authenticate, nameless, {}): AccessDeniedError,
            self.odoo.http._auth_method_bearer: UnauthorizedError,
            partial(self.odoo.db.check_super, SECRET): AccessDeniedError,
        }
        report = (
            "the sign-in log failed: RuntimeError in raising, line N "
            f'address="{ADDRESS}"'
        )
        for broken, reported in ((["info"], [report]), (["info", "error"], [])):
            for call, error in refusals.items():
                self.odoo.output.seek(0)
                self.odoo.output.truncate()
                with (
                    self.subTest(call=call, broken=broken),
                    patch.multiple(self.odoo.logger, **dict.fromkeys(broken, raising)),
                ):
                    raised, lines = self.attempt(call, ADDRESS)
                    self.assertIsInstance(raised, error)
                    self.assertEqual(
                        reported,
                        [re.sub(r"line \d+", "line N", line) for line in lines],
                    )

    def test_an_account_the_database_does_not_answer_for_changes_no_answer(self):
        users = self.odoo.users()
        with patch.object(users, "browse", raising, create=True):
            raised, lines = self.attempt(
                partial(users._check_uid_passwd, KNOWN_USER_ID, SECRET), ADDRESS
            )
        self.assertIsInstance(raised, AccessDeniedError)
        (line,) = lines
        self.assertIn("the sign-in log failed: RuntimeError in raising, line ", line)
        self.assertNotIn(SECRET, line)

    def test_only_an_address_is_written_as_address(self):
        cases = {
            "2001:db8::7": "2001:db8::7",
            "fe80::1%eth0\n2026-12-24 forged": "fe80::1",
            "\u00ff" * 9000: "invalid",
            "%s": "invalid",
            "": "invalid",
        }
        for sent, written in cases.items():
            with self.subTest(sent=sent[:20]):
                self.odoo.output.seek(0)
                self.odoo.output.truncate()
                _, lines = self.attempt(lambda: self.odoo.logger.info("line"), sent)
                self.assertEqual(lines, [f'line address="{written}"'])

    def test_a_line_outside_a_request_names_no_address(self):
        self.attempt(lambda: None, ADDRESS)
        self.odoo.logger.info("started")
        self.assertTrue(self.odoo.output.getvalue().endswith("hooks: started\n"))


class TestShippedCap(unittest.TestCase):
    def test_the_shipped_cap_keeps_the_longest_line_below_the_split(self) -> None:
        flood = "\u00ff" * 20000
        with loaded(_environment()) as odoo:
            serve(
                odoo,
                "192.0.2.5",
                lambda: odoo.logger.info(
                    "Login failed for login:%s", flood, extra={"dbname": flood}
                ),
            )
            (line,) = odoo.output.getvalue().splitlines()
        self.assertLess(len(line.encode()), DOCKER_SPLIT_BYTES)
        self.assertTrue(line.endswith(' address="192.0.2.5"'))


if __name__ == "__main__":
    unittest.main()
