# covers: roles/web-app-openpost/tests/e2e/cli/openpost/**
"""The password of the database never stands in the list of processes while the probe asks the database."""

from __future__ import annotations

import base64
import importlib
import os
import sys
import unittest
from typing import TYPE_CHECKING
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

if TYPE_CHECKING:
    import types

CLI = PROJECT_ROOT / "roles/web-app-openpost/tests/e2e/cli"
PASSWORD = "only-for-this-test"


class _Settings(dict):
    def __missing__(self, name: str) -> str:
        if name.endswith("_B64"):
            return base64.b64encode(b"[]").decode()
        return "1" if name.endswith("_SECONDS") else "[]"


def _probe() -> tuple[types.ModuleType, types.ModuleType]:
    """
    Returns:
        The helpers and the crossposter checks of the probe, loaded without a deployment.
    """
    with (
        patch.object(os, "environ", _Settings()),
        patch.object(sys, "path", [str(CLI), *sys.path]),
        patch.dict(sys.modules),
        patch("urllib.request.install_opener"),
    ):
        return tuple(
            importlib.import_module(f"openpost.{name}")
            for name in ("api", "crossposter")
        )


class TestDatabasePassword(unittest.TestCase):
    def setUp(self) -> None:
        self.api, self.crossposter = _probe()

    def _assert_hidden(self, call: object) -> None:
        (argv,), options = call
        self.assertNotIn(PASSWORD, " ".join(argv))
        self.assertIn("PGPASSWORD", argv)
        self.assertEqual(options["env"]["PGPASSWORD"], PASSWORD)
        self.assertEqual(options["env"]["PATH"], os.environ["PATH"])

    def test_a_statement_of_the_crossposter_hides_it(self) -> None:
        with (
            patch.object(self.crossposter, "DB_PASSWORD", PASSWORD),
            patch.object(self.crossposter.subprocess, "Popen") as started,
        ):
            self.crossposter.psql("states")
        self._assert_hidden(started.call_args)

    def test_a_command_in_a_container_hides_it(self) -> None:
        with patch.object(self.api.subprocess, "run") as started:
            started.return_value.returncode = 0
            self.api.in_container("db", "psql", env={"PGPASSWORD": PASSWORD})
        self._assert_hidden(started.call_args)


if __name__ == "__main__":
    unittest.main()
