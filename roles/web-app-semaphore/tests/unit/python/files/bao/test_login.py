from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import sys
import tempfile
import types
import unittest
import unittest.mock as mock
from pathlib import Path

PYTHON_DIR = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files._semaphore_fake"
).PYTHON_DIR
TASK = {
    "BAO_ADDR": "https://openbao.example.org",
    "BAO_CACERT": "/etc/ssl/certs/infinito-ca.pem",
    "BAO_ROLE": "members",
    "SEMAPHORE_JWT": "header.claims.signature",
}


class OpenBaoError(Exception):
    pass


def load_login():
    spec = importlib.util.spec_from_file_location(
        "bao_login_under_test", PYTHON_DIR / "bao" / "login.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BaoLoginTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name)
        self.token = self.tmp / "bao-token"
        self.logins = []

    def run_login(self, refuse=False):
        def login(environ):
            self.logins.append(sorted(environ))
            if refuse:
                raise OpenBaoError(
                    "OpenBao refused the task token login to auth/jwt role members (HTTP 403)"
                )
            return types.SimpleNamespace(token="s.tasktoken")

        client = types.SimpleNamespace(login=login, OpenBaoError=OpenBaoError)
        env = {
            "INFINITO_SRC_DIR": str(self.tmp / "src"),
            "BAO_TOKEN": "s.operatortoken",
            **TASK,
        }
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.dict(sys.modules, {"utils.openbao_client": client}),
            mock.patch.object(sys, "path", list(sys.path)),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = load_login().main([str(self.token)], env)
        return code, out.getvalue(), err.getvalue()

    def test_the_wrapper_logs_in_with_the_task_token_only(self):
        code, out, err = self.run_login()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.logins, [sorted(TASK)])
        token = self.token.read_text()  # nocheck: cache-read tempdir
        self.assertEqual(token, "s.tasktoken")
        self.assertEqual(self.token.stat().st_mode & 0o777, 0o600)
        self.assertEqual(out, "")

    def test_a_refused_login_writes_no_token(self):
        code, _, err = self.run_login(refuse=True)
        self.assertEqual(code, 1)
        self.assertIn("bao/login.py: OpenBao refused", err)
        self.assertFalse(self.token.exists())


if __name__ == "__main__":
    unittest.main()
