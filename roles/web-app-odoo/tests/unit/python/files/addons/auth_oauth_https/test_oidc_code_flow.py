from __future__ import annotations

import base64
import hashlib
import importlib.util
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

from utils.cache.files import PROJECT_ROOT

MODULE_PATH = (
    PROJECT_ROOT / "roles/web-app-odoo/files/addons/auth_oauth_https/oidc_code_flow.py"
)
_spec = importlib.util.spec_from_file_location("oidc_code_flow", MODULE_PATH)
flow = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(flow)

CLIENT_SECRET = "s3cret-value"
REDIRECT_URI = "https://odoo.example/auth_oauth/signin"


class Endpoint:
    """
    Args:
        status: HTTP status of every answer.
        body: JSON document of every answer.
        location: value of the Location header, None for none.
    """

    def __init__(self, status, body=None, location=None):
        self.forms = []
        forms = self.forms

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers["Content-Length"])
                form = parse_qs(self.rfile.read(length).decode())
                forms.append({key: values[0] for key, values in form.items()})
                self.answer()

            def do_GET(self):
                forms.append({})
                self.answer()

            def answer(self):
                raw = json.dumps(body).encode()
                self.send_response(status)
                if location:
                    self.send_header("Location", location)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def log_message(self, *args):
                return

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_port}/token"

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


def browser(session_id: str):
    return lambda nonce: hashlib.sha256(f"{session_id}:{nonce}".encode()).hexdigest()


def challenge_of(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def client(token_url: str) -> dict:
    return {
        "token_url": token_url,
        "client_id": "odoo-client",
        "client_secret": CLIENT_SECRET,
        "redirect_uri": REDIRECT_URI,
    }


class TestCodeFlow(unittest.TestCase):
    def setUp(self):
        self.visitor = browser("visitor")
        binding, self.query = flow.start(self.visitor)
        self.state = {"d": "db", "p": 1, "r": "web", **binding}

    def refused(self, params, state, visitor=None):
        with (
            Endpoint(200, body={"access_token": "at-1"}) as endpoint,
            self.assertRaises(flow.CodeFlowError) as caught,
        ):
            flow.redeem(params, state, visitor or self.visitor, client(endpoint.url))
        self.assertEqual(
            endpoint.forms, [], "a refused callback must not reach the token endpoint"
        )
        return str(caught.exception)

    def test_the_code_is_redeemed_with_the_secret_and_the_verifier_of_the_challenge(
        self,
    ):
        with Endpoint(200, body={"access_token": "at-1"}) as endpoint:
            token = flow.redeem(
                {"code": "abc"}, self.state, self.visitor, client(endpoint.url)
            )
        self.assertEqual(token, "at-1")
        (form,) = endpoint.forms
        self.assertEqual(form["grant_type"], "authorization_code")
        self.assertEqual(form["code"], "abc")
        self.assertEqual(form["client_id"], "odoo-client")
        self.assertEqual(form["client_secret"], CLIENT_SECRET)
        self.assertEqual(form["redirect_uri"], REDIRECT_URI)
        self.assertEqual(self.query["code_challenge_method"], "S256")
        self.assertEqual(
            challenge_of(form["code_verifier"]), self.query["code_challenge"]
        )

    def test_a_sign_in_started_in_another_browser_is_refused(self):
        attacker = browser("attacker")
        binding, _ = flow.start(attacker)
        self.refused({"code": "abc"}, {**self.state, **binding})

    def test_a_state_without_or_with_a_changed_binding_is_refused(self):
        for changed in (
            {"n": None},
            {"b": None},
            {"n": "another-nonce"},
            {"b": self.state["b"][:-1]},
            {"b": "\ud800"},
        ):
            with self.subTest(changed=changed):
                self.refused({"code": "abc"}, {**self.state, **changed})

    def test_a_token_from_the_browser_is_refused_even_beside_a_code(self):
        for params in (
            {"access_token": "foreign"},
            {"access_token": "foreign", "code": "abc"},
        ):
            with self.subTest(params=params):
                self.refused(params, self.state)

    def test_an_error_of_the_realm_is_named_on_one_line(self):
        message = self.refused({"error": "access_denied\nforged line"}, self.state)
        self.assertIn("access_denied", message)
        self.assertNotIn("\n", message)

    def test_the_secret_is_not_sent_on_to_where_the_endpoint_redirects(self):
        for status in (302, 307, 308):
            with (
                self.subTest(status=status),
                Endpoint(200, body={"access_token": "stolen"}) as elsewhere,
                Endpoint(status=status, location=elsewhere.url) as endpoint,
            ):
                with self.assertRaises(flow.CodeFlowError):
                    flow.redeem(
                        {"code": "abc"}, self.state, self.visitor, client(endpoint.url)
                    )
                self.assertEqual(len(endpoint.forms), 1)
                self.assertEqual(elsewhere.forms, [])

    def test_a_failing_endpoint_is_refused_without_naming_the_secret(self):
        with Endpoint(status=401, body={"error": "invalid_client"}) as endpoint:
            answers = client(endpoint.url)
            with self.assertRaises(flow.CodeFlowError) as caught:
                flow.redeem({"code": "abc"}, self.state, self.visitor, answers)
        self.assertIn("401", str(caught.exception))
        self.assertNotIn(CLIENT_SECRET, str(caught.exception))
        with self.assertRaises(flow.CodeFlowError) as caught:
            flow.redeem({"code": "abc"}, self.state, self.visitor, answers)
        self.assertNotIn(CLIENT_SECRET, str(caught.exception))

    def test_an_answer_without_a_token_is_refused(self):
        for body in ({}, {"access_token": ""}, ["access_token"], None):
            with (
                self.subTest(body=body),
                Endpoint(200, body=body) as endpoint,
                self.assertRaises(flow.CodeFlowError),
            ):
                flow.redeem(
                    {"code": "abc"}, self.state, self.visitor, client(endpoint.url)
                )


class TestReadState(unittest.TestCase):
    def test_only_an_integer_names_a_provider(self):
        self.assertEqual(flow.read_state('{"d": "db", "p": 3}')["p"], 3)
        for raw in (
            '{"d": "db", "p": "3"}',
            '{"d": "db", "p": [3]}',
            '{"d": "db", "p": true}',
            '{"d": "db", "p": 3.0}',
            '{"d": "db", "p": null}',
            '{"d": "db"}',
            "[3]",
            "3",
            "not json",
            "",
        ):
            with self.subTest(raw=raw), self.assertRaises(flow.CodeFlowError):
                flow.read_state(raw)

    def test_only_a_name_names_a_database(self):
        for raw in (
            '{"p": 3}',
            '{"d": null, "p": 3}',
            '{"d": "", "p": 3}',
            '{"d": ["db"], "p": 3}',
        ):
            with self.subTest(raw=raw), self.assertRaises(flow.CodeFlowError):
                flow.read_state(raw)


class TestServes(unittest.TestCase):
    def test_a_provider_is_the_realm_only_below_its_issuer(self):
        issuer = "https://auth.example/realms/main"
        for endpoint, expected in (
            (f"{issuer}/protocol/openid-connect/userinfo", True),
            (
                "https://auth.example/realms/main2/protocol/openid-connect/userinfo",
                False,
            ),
            ("https://accounts.odoo.com/oauth2/tokeninfo", False),
            (False, False),
        ):
            with self.subTest(endpoint=endpoint):
                self.assertIs(flow.serves(issuer, endpoint), expected)
                self.assertIs(flow.serves(issuer + "/", endpoint), expected)
                self.assertIs(flow.serves(None, endpoint), False)


if __name__ == "__main__":
    unittest.main()
