from __future__ import annotations

import importlib
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from ._fake_bao import install, read_state, run

_unit = importlib.import_module(
    "roles.web-app-openbao.tests.lint.python.test_tenant_versions"
)


def command() -> list[str]:
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["quote"] = lambda value: shlex.quote(str(value))
    values = _unit.role_vars()
    rendered = environment.from_string(
        _unit.versions_task()["ansible.builtin.shell"]
    ).render(
        OPENBAO_LOCAL_CID="openbao",
        OPENBAO_TENANT_MOUNT=values["OPENBAO_TENANT_MOUNT"],
        OPENBAO_TENANT_MAX_VERSIONS=values["OPENBAO_TENANT_MAX_VERSIONS"],
    )
    return ["sh", "-c", rendered]


class TestTenantVersions(unittest.TestCase):
    def setUp(self) -> None:
        self.scratch = Path(tempfile.mkdtemp())
        self.env = install(self.scratch)

    def tearDown(self) -> None:
        shutil.rmtree(self.scratch, ignore_errors=True)

    def test_a_fresh_tenant_mount_keeps_one_version(self) -> None:
        result = run(command(), self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OPENBAO_CHANGED", result.stdout)
        state = read_state(self.scratch)
        self.assertEqual(state["config"]["tenant/config"]["max_versions"], "1")

    def test_a_converged_mount_is_not_written_again(self) -> None:
        run(command(), self.env)
        result = run(command(), self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("OPENBAO_CHANGED", result.stdout)
        self.assertEqual(read_state(self.scratch)["writes"], ["tenant/config"])

    def test_a_refused_write_fails_the_task(self) -> None:
        result = run(command(), {**self.env, "FAKE_BAO_WRITE_FAIL": "1"})
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("OPENBAO_CHANGED", result.stdout)


if __name__ == "__main__":
    unittest.main()
