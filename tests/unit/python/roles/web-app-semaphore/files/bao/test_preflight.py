# covers: roles/web-app-semaphore/** tests/unit/*/roles/web-app-semaphore/** utils/** group_vars/** plugins/** library/** templates/** cli/__init__.py cli/administration/__init__.py cli/administration/deploy/__init__.py cli/administration/deploy/dedicated/__init__.py cli/administration/deploy/dedicated/apps.py cli/administration/deploy/dedicated/command.py cli/administration/deploy/dedicated/modes.py cli/administration/deploy/dedicated/openbao.py cli/administration/deploy/dedicated/paths.py cli/administration/deploy/dedicated/proc.py cli/administration/deploy/dedicated/runner.py cli/administration/inventory/__init__.py cli/administration/inventory/credentials/__init__.py cli/administration/inventory/credentials/__main__.py cli/administration/inventory/credentials/emit.py cli/administration/inventory/credentials/openbao.py cli/administration/inventory/credentials/overrides.py cli/administration/inventory/credentials/prompts.py cli/administration/inventory/credentials/vault.py cli/administration/inventory/gateway/__init__.py cli/administration/inventory/gateway/plan.py cli/administration/inventory/onion/__init__.py cli/administration/inventory/provision/__init__.py cli/administration/inventory/provision/cli.py cli/administration/inventory/provision/credentials_generator.py cli/administration/inventory/provision/email_policy.py cli/administration/inventory/provision/filters.py cli/administration/inventory/provision/host_vars.py cli/administration/inventory/provision/inventory_generator.py cli/administration/inventory/provision/mirror_overrides.py cli/administration/inventory/provision/network_mode.py cli/administration/inventory/provision/passwords.py cli/administration/inventory/provision/project.py cli/administration/inventory/provision/remote_gateway.py cli/administration/inventory/provision/role_resolver.py cli/administration/inventory/provision/services/__init__.py cli/administration/inventory/provision/services/disabled_conflicts.py cli/administration/inventory/provision/services/disabler.py cli/administration/inventory/provision/subprocess_runner.py cli/administration/inventory/provision/tor_node.py cli/administration/inventory/provision/users_generator.py cli/administration/inventory/provision/yaml_io.py cli/administration/inventory/ruamel_io.py cli/administration/inventory/user_renames.py cli/administration/inventory/validate/__init__.py cli/administration/inventory/validate/__main__.py cli/administration/inventory/validate/api.py cli/administration/inventory/validate/applications.py cli/administration/inventory/validate/hosts.py cli/administration/inventory/validate/keys.py cli/administration/inventory/validate/loaders.py cli/administration/inventory/validate/mail.py cli/administration/inventory/validate/open_subtrees.py cli/administration/inventory/validate/pinned_passwords.py cli/administration/inventory/validate/swarm_storage.py cli/administration/inventory/validate/users.py cli/administration/inventory/validate/variables.py cli/administration/roles/__init__.py cli/administration/roles/declaration.py cli/administration/roles/inventory.py cli/administration/roles/manifest.py cli/administration/roles/marker.py cli/administration/roles/paths.py cli/administration/roles/placement.py cli/administration/roles/pull/__init__.py cli/administration/roles/pull/command.py cli/administration/roles/source.py cli/meta/__init__.py cli/meta/roles/__init__.py cli/meta/roles/applications/__init__.py cli/meta/roles/applications/role_name/__init__.py cli/meta/roles/applications/role_name/__main__.py cli/meta/roles/services/__init__.py cli/meta/roles/services/called/__init__.py cli/meta/runtime/__init__.py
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
