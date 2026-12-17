from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import sys
import types
import unittest
import unittest.mock as mock

PYTHON_DIR = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files._semaphore_fake"
).PYTHON_DIR
PACKAGE = ("cli", "administration", "deploy", "dedicated")
PLAY = ["python", "-c", "play", "--limit", "host"]


class OpenBaoPreflightError(Exception):
    pass


def load_preflight():
    spec = importlib.util.spec_from_file_location(
        "bao_preflight_under_test", PYTHON_DIR / "bao" / "preflight.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class BaoPreflightTests(unittest.TestCase):
    def setUp(self):
        self.prepared = []
        self.played = []

    def run_preflight(self, args, refuse=False):
        def prepare(inventory, environ):
            self.prepared.append(inventory)
            if refuse:
                raise OpenBaoPreflightError(
                    "the reference tenant/data/ws-x/key is missing"
                )
            environ["BAO_TOKEN"] = "s.stubtoken"
            return 0

        def run(program, argv, env):
            self.played.append((program, argv, "BAO_TOKEN" in env))

        stub = types.SimpleNamespace(
            prepare=prepare, OpenBaoPreflightError=OpenBaoPreflightError
        )
        err = io.StringIO()
        with (
            mock.patch.dict(sys.modules, {".".join((*PACKAGE, "openbao")): stub}),
            mock.patch.object(sys, "path", list(sys.path)),
            contextlib.redirect_stderr(err),
        ):
            code = load_preflight().main(args, {"INFINITO_SRC_DIR": "/src"}, run=run)
        return code, err.getvalue()

    def test_the_play_runs_with_the_token_after_the_preflight(self):
        code, err = self.run_preflight(["inventory/devices.yml", *PLAY])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.prepared, ["inventory/devices.yml"])
        self.assertEqual(self.played, [("python", PLAY, True)])

    def test_a_refused_preflight_never_runs_the_play(self):
        code, err = self.run_preflight(["inventory/devices.yml", *PLAY], refuse=True)
        self.assertEqual(code, 1)
        self.assertIn(
            "bao/preflight.py: the reference tenant/data/ws-x/key is missing", err
        )
        self.assertTrue(self.prepared)
        self.assertEqual(self.played, [])

    def test_a_command_line_without_the_play_is_refused_before_the_preflight(self):
        code, err = self.run_preflight(["inventory/devices.yml"])
        self.assertEqual(code, 2)
        self.assertIn("bao/preflight.py: expects the inventory and the play", err)
        self.assertEqual(self.prepared, [])

    def test_the_stub_keeps_the_interface_of_the_real_preflight(self):
        real = importlib.import_module(".".join((*PACKAGE, "openbao")))
        self.assertTrue(callable(real.prepare))
        self.assertTrue(issubclass(real.OpenBaoPreflightError, Exception))


if __name__ == "__main__":
    unittest.main()
