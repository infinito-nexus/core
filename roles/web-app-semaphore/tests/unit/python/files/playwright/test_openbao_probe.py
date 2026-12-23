# covers: ** reason: observe recorded it reading the repository as a whole
from __future__ import annotations

import io
import json
import socket
import tempfile
import threading
import unittest
import unittest.mock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

PROBE = (
    PROJECT_ROOT
    / "roles"
    / "web-app-semaphore"
    / "tests"
    / "e2e"
    / "playwright"
    / "openbao_probe.py"
)
ONION = f"http://openbao.{'a' * 56}.onion"
ROLE = "ws-probe"
OTHER_ROLE = "ws-probe-provision"
TOKEN = "s.probe"
OWN = "tenant/data/ws-probe/playwright-isolation-probe"
FOREIGN = "platform/data/provision/hetzner"
DROPPED = "tenant/data/ws-probe/connection-dropped"
LOGIN = "/v1/auth/jwt/login"
REVOKE = "/v1/auth/token/revoke-self"


def _load():
    """Returns:
    The module ``tests/e2e/playwright/openbao_probe.py``.
    """
    spec = spec_from_file_location("semaphore_openbao_probe", str(PROBE))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


probe = _load()


class _OpenBaoBehindProxy(BaseHTTPRequestHandler):
    def _answer(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        self.server.seen.append((self.command, self.path))
        path = self.path.removeprefix(self.server.origin)
        token = self.headers.get("X-Vault-Token")
        if path == f"/v1/{DROPPED}":
            return
        if path == LOGIN and body.get("role") == ROLE:
            status, answer = 200, {"auth": {"client_token": TOKEN}}
        elif path == LOGIN:
            status, answer = 400, {"errors": ["role could not be found"]}
        elif path == REVOKE and token == TOKEN:
            status, answer = 204, None
        elif path == f"/v1/{OWN}" and token == TOKEN:
            status, answer = 404, {"errors": []}
        else:
            status, answer = 403, {"errors": ["permission denied"]}
        payload = b"" if answer is None else json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        self._answer()

    def do_POST(self):
        self._answer()

    def log_message(self, *args):
        return None


def _lines(out, kind):
    """Args:
        out: the probe output.
        kind: the word after ``PROBE``.

    Returns:
        The rest of every ``PROBE <kind>`` line.
    """
    prefix = f"PROBE {kind} "
    return [
        line[len(prefix) :]
        for line in out.getvalue().splitlines()
        if line.startswith(prefix)
    ]


def _closed_origin():
    """Returns:
    An http origin on a loopback port nothing listens on.
    """
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    return f"http://127.0.0.1:{port}"


class OpenBaoProbeTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _OpenBaoBehindProxy)
        self.server.seen = []
        self.server.origin = ONION
        threading.Thread(
            target=self.server.serve_forever,
            kwargs={"poll_interval": 0.01},
            daemon=True,
        ).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.env = {
            "EGRESS_PROXY": f"127.0.0.1:{self.server.server_address[1]}",
            "SEMAPHORE_JWT": "header.claims.signature",
        }

    def run_probe(self, *argv, env=None):
        out, err = io.StringIO(), io.StringIO()
        code = probe.main(list(argv), self.env if env is None else env, out, err)
        return code, out, err.getvalue()

    def test_isolation_reaches_an_onion_origin_through_the_egress_proxy(self):
        code, out, err = self.run_probe("isolation", ONION, "none", ROLE, OWN, FOREIGN)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(_lines(out, "env"), sorted(self.env))
        self.assertEqual(_lines(out, "status"), [f"{OWN} 404", f"{FOREIGN} 403"])
        self.assertEqual(
            self.server.seen,
            [
                ("POST", ONION + LOGIN),
                ("GET", f"{ONION}/v1/{OWN}"),
                ("GET", f"{ONION}/v1/{FOREIGN}"),
                ("POST", ONION + REVOKE),
            ],
        )

    def test_logins_report_every_role_and_revoke_each_granted_token(self):
        code, out, err = self.run_probe("logins", ONION, "none", ROLE, OTHER_ROLE)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(_lines(out, "login"), [f"{ROLE} 200", f"{OTHER_ROLE} 400"])
        self.assertEqual(
            self.server.seen,
            [
                ("POST", ONION + LOGIN),
                ("POST", ONION + REVOKE),
                ("POST", ONION + LOGIN),
            ],
        )

    def test_a_path_without_an_answer_reports_000_and_the_token_is_still_revoked(self):
        code, out, err = self.run_probe(
            "isolation", ONION, "none", ROLE, OWN, DROPPED, FOREIGN
        )
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(
            _lines(out, "status"), [f"{OWN} 404", f"{DROPPED} 000", f"{FOREIGN} 403"]
        )
        self.assertEqual(self.server.seen[-1], ("POST", ONION + REVOKE))

    def test_logins_without_a_role_report_no_login(self):
        code, out, err = self.run_probe("logins", ONION, "none")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(_lines(out, "login"), [])
        self.assertEqual(self.server.seen, [])

    def test_a_refused_login_reports_no_status(self):
        code, out, _ = self.run_probe("isolation", ONION, "none", OTHER_ROLE, FOREIGN)
        self.assertEqual(code, 1)
        self.assertEqual(_lines(out, "login"), ["failed 400"])
        self.assertEqual(_lines(out, "status"), [])

    def test_negative_control_without_the_egress_proxy_nothing_answers_and_no_status_is_reported(
        self,
    ):
        origin = _closed_origin()
        env = {"SEMAPHORE_JWT": "header.claims.signature"}
        code, out, err = self.run_probe(
            "isolation", origin, "none", ROLE, FOREIGN, env=env
        )
        self.assertEqual(code, 1)
        self.assertIn(f"OpenBao at {origin} gave no answer to POST {LOGIN}", err)
        self.assertEqual(_lines(out, "status"), [])
        self.assertEqual(self.server.seen, [])


class _Context:
    def __init__(self):
        self.loaded = []

    def load_verify_locations(self, cafile):
        self.loaded.append(cafile)


class CaFileTests(unittest.TestCase):
    def loaded(self, env, cafile):
        """Args:
            env: the task environment.
            cafile: the <cafile> argument.

        Returns:
            Every CA file the probe's TLS context loads.
        """
        context = _Context()
        with unittest.mock.patch.object(
            probe.ssl, "create_default_context", return_value=context
        ):
            probe.opener(cafile, env)
        return context.loaded

    def test_the_tasks_bao_cacert_wins_over_the_cafile_argument(self):
        with tempfile.TemporaryDirectory() as root:
            task_ca, argument_ca = Path(root, "task.pem"), Path(root, "argument.pem")
            task_ca.touch()
            argument_ca.touch()
            missing = str(Path(root, "missing.pem"))
            self.assertEqual(
                self.loaded({"BAO_CACERT": str(task_ca)}, str(argument_ca)),
                [str(task_ca)],
            )
            self.assertEqual(
                self.loaded({"BAO_CACERT": missing}, str(argument_ca)),
                [str(argument_ca)],
            )
            self.assertEqual(self.loaded({}, str(argument_ca)), [str(argument_ca)])
            self.assertEqual(self.loaded({}, missing), [])


if __name__ == "__main__":
    unittest.main()
