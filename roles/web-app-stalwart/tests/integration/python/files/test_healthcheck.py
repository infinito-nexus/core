from __future__ import annotations

import base64
import os
import subprocess
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-stalwart/files/shell/healthcheck.sh"
ADMIN = "line:p\"a\\s's$w%rd: {x}"
RELOAD = '{"methodCalls": [["x:Action/set", {}, "c0"]]}'
KEYCLOAK_PAGE = '{"authorization_endpoint":"https://keycloak.example/auth"}'
OWN_PAGE = '{"issuer":"","authorization_endpoint":"/login"}'


class _Server(ThreadingHTTPServer):
    def __init__(self, answers: dict[str, tuple[int, str]]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, str, str]] = []
        super().__init__(("127.0.0.1", 0), _Handler)


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def _answer(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length).decode()
        login = self.headers.get("Authorization") or ""
        self.server.calls.append((self.path, login, body))
        status, text = self.server.answers.get(self.path, (404, ""))
        self.send_response(status)
        self.send_header("Content-Length", str(len(text)))
        self.end_headers()
        self.wfile.write(text.encode())

    def do_GET(self) -> None:
        self._answer()

    def do_POST(self) -> None:
        self._answer()

    def log_message(self, *_args: object) -> None:
        return


class TestHealthcheck(unittest.TestCase):
    def _serve(self, answers: dict[str, tuple[int, str]]) -> _Server:
        server = _Server(answers)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def _check(
        self, page: str, keycloak: int, live: int = 200, reload: int = 200
    ) -> tuple[int, list[tuple[str, str, str]]]:
        """Run the health check against a stand-in Stalwart and Keycloak.

        Args:
            page: what Stalwart answers where a mail client asks for the sign-in.
            keycloak: status of the discovery document, 0 without SSO.
            live: status of Stalwart's own liveness page.
            reload: status of the request that reloads the settings.

        Returns:
            The exit code and every reload Stalwart received.
        """
        stalwart = self._serve(
            {
                "/healthz/live": (live, ""),
                "/api/discover/healthcheck@mail.example": (200, page),
                "/jmap/": (reload, "{}"),
            }
        )
        issuer = self._serve({"/realm": (keycloak or 404, "{}")})
        done = subprocess.run(
            ["sh", str(SCRIPT)],
            env={
                "PATH": os.environ["PATH"],
                "http_proxy": "http://127.0.0.1:1",
                "HEALTHCHECK_URL": f"http://127.0.0.1:{stalwart.server_port}",
                "HEALTHCHECK_ADDRESS": "healthcheck@mail.example",
                "HEALTHCHECK_ISSUER": (
                    f"http://127.0.0.1:{issuer.server_port}/realm" if keycloak else ""
                ),
                "HEALTHCHECK_PROXY": "",
                "HEALTHCHECK_RELOAD": RELOAD,
                "STALWART_RECOVERY_ADMIN": ADMIN,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done.returncode, [c for c in stalwart.calls if c[0] == "/jmap/"]

    def test_a_stalwart_that_missed_keycloak_reloads_once_keycloak_answers(self):
        login = "Basic " + base64.b64encode(ADMIN.encode()).decode()
        self.assertEqual(
            self._check(OWN_PAGE, keycloak=200), (0, [("/jmap/", login, RELOAD)])
        )

    def test_mail_goes_on_while_keycloak_is_down(self):
        self.assertEqual(self._check(OWN_PAGE, keycloak=503), (0, []))

    def test_a_working_sign_in_is_left_alone(self):
        self.assertEqual(self._check(KEYCLOAK_PAGE, keycloak=200), (0, []))

    def test_the_own_page_is_right_without_sso(self):
        self.assertEqual(self._check(OWN_PAGE, keycloak=0), (0, []))

    def test_a_refused_reload_does_not_restart_the_mail_server(self):
        code, reloads = self._check(OWN_PAGE, keycloak=200, reload=500)
        self.assertEqual((code, len(reloads)), (0, 1))

    def test_a_dead_server_is_unhealthy(self):
        self.assertEqual(self._check(OWN_PAGE, keycloak=200, live=503), (1, []))


if __name__ == "__main__":
    unittest.main()
