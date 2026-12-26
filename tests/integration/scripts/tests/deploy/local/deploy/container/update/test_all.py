"""``make compose-network-migrate`` redeploys the running stack with ``--migrate``."""

from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "local"
    / "deploy"
    / "container"
    / "update"
    / "all.sh"
)
TARGET = "compose-network-migrate"
PRINT_ARGS = "#!/bin/sh\nprintf '%s\\n' \"$@\"\n"
PRINT_DEPLOY = (
    "#!/bin/sh\n"
    'printf \'%s\\n\' "mode=$mode" "apps=${apps-unset}" '
    '"bundles=${bundles-unset}" "INFINITO_MIGRATE=$INFINITO_MIGRATE" "$@"\n'
)


class NetworkMigrateTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        entry = self.root / "src" / "scripts" / "docker" / "entry.sh"
        entry.parent.mkdir(parents=True)
        entry.write_text("#!/bin/sh\n")
        entry.chmod(0o755)
        infinito = self.root / "bin" / "infinito"
        infinito.parent.mkdir()
        infinito.write_text(PRINT_ARGS)
        infinito.chmod(0o755)
        self.env = {
            "PATH": f"{self.root / 'bin'}:/usr/bin:/bin",
            "BASH_ENV": "",
            "INFINITO_SRC_DIR": str(self.root / "src"),
            "INFINITO_INVENTORY_FILE": "/etc/inventories/local/devices.yml",
            "INFINITO_INVENTORY_PASSWORD_FILE": "/etc/inventories/local/.password",  # nocheck: driver-injected-per-invocation
            "INFINITO_LIMIT_HOST": "localhost",
            "INFINITO_DEBUG": "false",
        }

    def _deploy(self, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(SCRIPT)],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def _deploy_args(self, migrate: str) -> list[str]:
        result = self._deploy(INFINITO_MIGRATE=migrate)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout.split(">>> running:\n", 1)[1].splitlines()[1:]

    def test_the_target_updates_every_app_with_migrate(self) -> None:
        bash = self.root / "make-bin" / "bash"
        bash.parent.mkdir()
        bash.write_text(PRINT_DEPLOY)
        bash.chmod(0o755)
        result = subprocess.run(
            [
                "make",
                "--no-print-directory",
                "-s",
                "-C",
                str(PROJECT_ROOT),
                TARGET,
                "BASH_ENV=",
            ],
            env={"PATH": f"{bash.parent}:/usr/bin:/bin"},
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            result.stdout.splitlines(),
            [
                "mode=update",
                "apps=",
                "bundles=",
                "INFINITO_MIGRATE=true",
                "scripts/tests/deploy/local/deploy/main.sh",
            ],
        )

    def test_migrate_reaches_the_dedicated_deploy(self) -> None:
        args = self._deploy_args("true")
        self.assertEqual(
            args[:4],
            [
                "administration",
                "deploy",
                "dedicated",
                self.env["INFINITO_INVENTORY_FILE"],
            ],
        )
        self.assertEqual(args.count("--migrate"), 1)

    def test_an_update_without_migrate_keeps_the_networks(self) -> None:
        self.assertNotIn("--migrate", self._deploy_args("false"))

    def test_a_missing_migrate_value_refuses_the_deploy(self) -> None:
        result = self._deploy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("INFINITO_MIGRATE must be set", result.stderr)
        self.assertNotIn("administration", result.stdout)


if __name__ == "__main__":
    unittest.main()
