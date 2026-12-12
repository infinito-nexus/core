from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPTS = PROJECT_ROOT / "scripts" / "github" / "custom_roles"
TOKEN_ENV = "INFINITO_CUSTOM_ROLES_TOKEN"  # nocheck: workflow-injected credential the script under test reads
INVENTORY_ENV = "INFINITO_CUSTOM_ROLES_INVENTORY"  # nocheck: run-time path the prepare step hands the script under test
TOKEN = "ghs_fixture_installation_token"
CREDENTIAL_PROBE = (
    "#!/usr/bin/env bash\n"
    "printf 'protocol=https\\nhost=github.com\\n\\n' | git credential fill\n"
)
STUB_LOADER = 'PYTHON="${STUB_PYTHON}"\n'
FAILING_LOADER = "exit 3\n"


class TestPull(unittest.TestCase):
    def run_pull(
        self, checkout_name: str, loader: str
    ) -> tuple[subprocess.CompletedProcess, Path]:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        base = Path(scratch.name)
        checkout = base / checkout_name
        (checkout / "scripts" / "github").mkdir(parents=True)
        shutil.copytree(SCRIPTS, checkout / "scripts" / "github" / "custom_roles")
        env_dir = checkout / "scripts" / "meta" / "env"
        env_dir.mkdir(parents=True)
        (env_dir / "load.sh").write_text(loader, encoding="utf-8")
        probe = base / "probe"
        probe.write_text(CREDENTIAL_PROBE, encoding="utf-8")
        probe.chmod(0o755)
        inventory = base / "inventory" / "devices.yml"
        inventory.parent.mkdir()
        inventory.write_text("all: {}\n", encoding="utf-8")
        env = {
            "PATH": os.environ["PATH"],
            "HOME": str(base),
            "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_TERMINAL_PROMPT": "0",
            "STUB_PYTHON": str(probe),
            TOKEN_ENV: TOKEN,
            INVENTORY_ENV: str(inventory),
        }
        done = subprocess.run(
            ["bash", str(checkout / "scripts" / "github" / "custom_roles" / "pull.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return done, inventory

    def test_the_app_token_reaches_git_from_any_checkout_path(self):
        for name in ("check out", "chéck $out\tdir", "back\\slash"):
            with self.subTest(name=name):
                done, inventory = self.run_pull(name, STUB_LOADER)
                self.assertEqual(0, done.returncode, done.stderr)
                self.assertIn(f"password={TOKEN}", done.stdout.splitlines())
                self.assertFalse(inventory.parent.exists())

    def test_a_checkout_path_with_a_single_quote_is_refused(self):
        done, inventory = self.run_pull("it's", STUB_LOADER)
        self.assertEqual(1, done.returncode)
        self.assertIn("single quote", done.stderr)
        self.assertNotIn(TOKEN, done.stdout + done.stderr)
        self.assertFalse(inventory.parent.exists())

    def test_a_failing_env_loader_still_removes_the_inventory(self):
        done, inventory = self.run_pull("checkout", FAILING_LOADER)
        self.assertEqual(3, done.returncode, done.stderr)
        self.assertFalse(inventory.parent.exists())


if __name__ == "__main__":
    unittest.main()
