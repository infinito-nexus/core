"""Bring the Keycloak sign-in back after a start that missed the issuer.

One HTTP server stands in for Stalwart and for Keycloak. It keeps the behaviour
measured on Stalwart 1.3.2: the OIDC directory is opened at a start and on SIGHUP
only, a reload takes its time, one without the issuer drops the directory, and
the stored ``directoryId`` stays the same either way.
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from utils.cache.yaml import dump_yaml, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
SCRIPT = ROLE / "files" / "shell" / "healthcheck.sh"
ADMIN = "stalwartadmin"
PASSWORD = "pa\"ss\\wo$rd `x` 'y'"
REALM = "/realms/infinito"
DISCOVERY = f"{REALM}/.well-known/openid-configuration"
DIRECTORY = "k1"

CONTAINER = """#!/bin/sh
if [ "$1" = restart ]; then
  exec curl -sS -f --max-time 5 "$SERVER/control/restart"
fi
shift
[ "$1" = -i ] && shift
shift
exec "$@"
"""
FAST_CLOCK = {
    "date": '#!/bin/sh\nprintf x >> "$CLOCK"\necho $(($(wc -c < "$CLOCK") * 10))\n',
    "sleep": "#!/bin/sh\nexec /usr/bin/sleep 0.2\n",
}


def _program(path: Path, body: str) -> None:
    path.write_text(body)
    path.chmod(0o755)


class _Server(ThreadingHTTPServer):
    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), _Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.alive = True
        self.database_up = True
        self.issuer_up = True
        self.starts_find_the_issuer = True
        self.reloads_find_the_issuer = True
        self.connected = True
        self.reloads = 0

    @property
    def issuer(self) -> str:
        return self.url + REALM

    def reload(self, *_signal: object) -> None:
        self.reloads += 1
        threading.Timer(0.3, self._finish_reload).start()

    def _finish_reload(self) -> None:
        self.connected = self.issuer_up and self.reloads_find_the_issuer


class _Handler(BaseHTTPRequestHandler):
    server: _Server

    def do_GET(self) -> None:
        server = self.server
        if self.path == DISCOVERY:
            self._reply(200 if server.issuer_up else 503, {"issuer": server.issuer}, 2)
        elif self.path == "/control/restart":
            server.connected = server.starts_find_the_issuer
            self._reply(200, {})
        elif self.path.startswith("/healthz/"):
            self._reply(200 if server.alive else 503, {})
        elif self.path == "/api/discover/postmaster@mail.example":
            issuer = server.issuer if server.connected else "https://mail.example"
            self._reply(200 if server.database_up else 500, {"issuer": issuer})
        else:
            self._reply(404, {})

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers["Content-Length"]))
        login = base64.b64encode(f"{ADMIN}:{PASSWORD}".encode()).decode()
        if self.headers.get("Authorization") != f"Basic {login}":
            self._reply(401, {})
            return
        ((method, _arguments, call),) = json.loads(body)["methodCalls"]
        result = {"list": [{"id": "singleton", "directoryId": DIRECTORY}]}
        self._reply(200, {"methodResponses": [[method, result, call]]})

    def _reply(self, status: int, document: dict, indent: int | None = None) -> None:
        separators = None if indent else (",", ":")
        body = json.dumps(document, indent=indent, separators=separators).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args: object) -> None:
        return


class _WithServer(unittest.TestCase):
    def setUp(self) -> None:
        self.server = _Server()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        before = signal.signal(signal.SIGHUP, self.server.reload)
        self.addCleanup(signal.signal, signal.SIGHUP, before)
        self.programs = Path(tempfile.mkdtemp(prefix="oidc-reconnect-"))
        self.addCleanup(shutil.rmtree, self.programs)
        _program(self.programs / "container", CONTAINER)
        for name, body in FAST_CLOCK.items():
            _program(self.programs / name, body)

    def _environment(self, **values: str) -> dict[str, str]:
        return {
            **os.environ,
            "PATH": f"{self.programs}{os.pathsep}{os.environ['PATH']}",
            "CLOCK": str(self.programs / "clock"),
            "SERVER": self.server.url,
            "STALWART_LOCAL_BASE_URL": self.server.url,
            "STALWART_PROCESS_ID": str(os.getpid()),
            "STALWART_LOGIN_PROBE": "postmaster@mail.example",
            "STALWART_OIDC_ISSUER": self.server.issuer,
            "STALWART_OIDC_DISCOVERY": self.server.url + DISCOVERY,
            "STALWART_OIDC_PROXY": "",
            **values,
        }


@unittest.skipUnless(shutil.which("curl"), "curl is required")
class TestTheHealthcheck(_WithServer):
    def _check(self, mode: str, **values: str) -> int:
        result = subprocess.run(
            ["sh", str(SCRIPT), mode],
            env=self._environment(**values),
            capture_output=True,
            text=True,
            check=False,
        )
        self.output = result.stdout + result.stderr
        return result.returncode

    def test_it_reconnects_a_server_that_started_without_the_issuer(self):
        self.server.connected = False
        self.assertEqual(self._check("health"), 0, self.output)
        self.assertTrue(self.server.connected, self.output)
        self.assertEqual(self.server.reloads, 1)

    def test_it_leaves_a_connected_server_alone(self):
        for issuer_up in (True, False):
            with self.subTest(issuer_up=issuer_up):
                self.server.issuer_up = issuer_up
                self.assertEqual(self._check("login"), 0, self.output)
                self.assertTrue(self.server.connected)
                self.assertEqual(self.server.reloads, 0)

    def test_failing_logins_keep_the_mail_server_healthy(self):
        services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
        container_mode = services["stalwart"]["healthcheck"]["test"][-1]
        self.server.connected = False
        for case, reloads in (
            ("issuer_up", 0),
            ("reloads_find_the_issuer", 2),
            ("database_up", 0),
        ):
            with self.subTest(case=case):
                self.server.reloads = 0
                setattr(self.server, case, False)
                self.assertEqual(self._check(container_mode), 0, self.output)
                self.assertIn("Logins fail", self.output)
                self.assertEqual(self._check("login"), 1, self.output)
                self.assertEqual(self.server.reloads, reloads)
                setattr(self.server, case, True)

    def test_a_server_that_does_not_answer_is_unhealthy(self):
        self.server.alive = False
        self.assertEqual(self._check("health"), 1, self.output)

    def test_without_sso_only_the_server_itself_counts(self):
        self.server.connected = False
        self.assertEqual(self._check("login", STALWART_OIDC_ISSUER=""), 0, self.output)
        self.assertEqual(self.server.reloads, 0)


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook is required")
class TestTheDeferredRestart(_WithServer):
    def _deploy(self) -> int:
        work = self.programs
        (work / "roles").symlink_to(PROJECT_ROOT / "roles")
        variables = work / "variables.yml"
        dump_yaml(
            variables,
            {
                "application_id": "web-app-stalwart",
                "stalwart_oidc_dir_id": DIRECTORY,
                "DEPLOYMENT_MODE": "compose",
                "IS_COMPOSE_MODE": True,
                "IS_SWARM_MODE": False,
                "MASK_CREDENTIALS_IN_LOGS": True,
                "TIMEOUT_FACTOR": 1,
                "OIDC": {
                    "CLIENT": {
                        "ISSUER_URL": self.server.issuer,
                        "DISCOVERY_DOCUMENT": self.server.url + DISCOVERY,
                    }
                },
                "STACK_HOST": "localhost",
                "STALWART_ADMIN_USER": ADMIN,
                "STALWART_ADMIN_PASSWORD": PASSWORD,
                "STALWART_CONTAINER": "stalwart",
                "STALWART_CONTAINER_ADDRESS": "stalwart",
                "STALWART_HEALTHCHECK_CONTAINER_FILE": str(SCRIPT),
                "STALWART_JMAP_APPLICATION_GET": json.dumps(
                    {"methodCalls": [["x:Application/get", {}, "c0"]]}
                ),
                "STALWART_JMAP_TRANSIENT_ERRORS": ["serverUnavailable"],
                "STALWART_JMAP_URL": f"{self.server.url}/jmap/",
                "STALWART_LOCAL_BASE_URL": self.server.url,
                "STALWART_LOG_DIR": "/var/lib/stalwart",
                "STALWART_OIDC_SOCKS_PROXY": "",
            },
        )
        playbook = work / "play.yml"
        dump_yaml(
            playbook,
            [
                {
                    "hosts": "localhost",
                    "connection": "local",
                    "gather_facts": False,
                    "vars": {"ansible_python_interpreter": sys.executable},
                    "tasks": [
                        {
                            "include_role": {
                                "name": "web-app-stalwart",
                                "tasks_from": "11_oidc_restart.yml",
                            }
                        }
                    ],
                }
            ],
        )
        result = subprocess.run(
            [
                "ansible-playbook",
                "-i",
                "localhost,",
                "-e",
                f"@{variables}",
                str(playbook),
            ],
            cwd=str(PROJECT_ROOT),
            env=self._environment(
                ANSIBLE_CONFIG=str(PROJECT_ROOT / "ansible.cfg"),
                ANSIBLE_LOCAL_TEMP=str(work / "ansible-local"),
                ANSIBLE_REMOTE_TEMP=str(work / "ansible-remote"),
                ANSIBLE_NOCOLOR="1",
            ),
            capture_output=True,
            text=True,
            check=False,
        )
        self.output = result.stdout + result.stderr
        return result.returncode

    def test_a_restart_that_missed_the_issuer_ends_with_working_logins(self):
        self.server.starts_find_the_issuer = False
        self.assertEqual(self._deploy(), 0, self.output)
        self.assertTrue(self.server.connected, self.output)

    def test_a_directory_that_stays_down_fails_the_deploy(self):
        self.server.starts_find_the_issuer = False
        self.server.reloads_find_the_issuer = False
        self.assertNotEqual(self._deploy(), 0, self.output)
        self.assertIn("refuse every Keycloak token", self.output)


if __name__ == "__main__":
    unittest.main()
