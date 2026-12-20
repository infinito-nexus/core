from __future__ import annotations

import contextlib
import importlib
import importlib.util
import io
import shutil
import sys
import tempfile
import types
import unittest
import unittest.mock as mock
from pathlib import Path
from urllib.parse import urlsplit

from utils.cache.files import PROJECT_ROOT

PYTHON_DIR = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files._semaphore_fake"
).PYTHON_DIR
fake = importlib.import_module(
    "tests.unit.python.roles.web-app-semaphore.files.provision._fake_provision"
)
PACKAGE = ("cli", "administration", "deploy", "dedicated")
PLAY = ["python", "-c", "play", "--limit", "host"]
ERASED = f"tenant/{fake.WORKSPACE}/users/erika"
PERSON = {
    "email": "erika.mustermann@example.org",
    "firstname": "Erika",
    "lastname": "Mustermann",
}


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


class ErasedUserTests(unittest.TestCase):
    def setUp(self):
        mount, path = ERASED.split("/", 1)
        self.platform = fake.FakePlatform({f"{mount}/data/{path}": dict(PERSON)}, {})
        self.addCleanup(self.platform.stop)
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory)
        self.inventory = directory / "inventory.yml"
        fields = "".join(
            f"          {field}: {{openbao: '{ERASED}#{field}'}}\n" for field in PERSON
        )
        self.inventory.write_text(
            "all:\n  hosts:\n    host: {}\n  vars:\n    users:\n      erika:\n"
            + fields,
            encoding="utf-8",
        )
        self.played = []

    def deploy(self):
        """Returns:
        The exit code of the pre-flight at the pinned inventory and every
        line it printed, against the real pre-flight of the core tree and
        a fake OpenBao.
        """
        env = {
            "INFINITO_SRC_DIR": str(PROJECT_ROOT),
            "BAO_ADDR": self.platform.origin,
            "SEMAPHORE_JWT": fake.JWT,
            "BAO_ROLE": fake.ROLES[0],
        }
        out, err = io.StringIO(), io.StringIO()
        with (
            mock.patch.object(sys, "path", list(sys.path)),
            mock.patch("utils.openbao_client.checked_origin", urlsplit),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            code = load_preflight().main(
                [str(self.inventory), *PLAY],
                env,
                run=lambda _program, argv, _env: self.played.append(argv),
            )
        return code, out.getvalue() + err.getvalue()

    def test_an_erased_user_stops_a_pinned_deploy_naming_the_path_only(self):
        before, before_output = self.deploy()
        self.assertEqual(before, 0, before_output)
        mount, path = ERASED.split("/", 1)
        del self.platform.secrets[f"{mount}/data/{path}"]
        code, output = self.deploy()
        self.assertEqual(code, 1)
        self.assertEqual(self.played, [PLAY])
        self.assertIn(ERASED, output)
        logged = before_output + output
        self.assertEqual([value for value in PERSON.values() if value in logged], [])


if __name__ == "__main__":
    unittest.main()
