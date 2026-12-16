from __future__ import annotations

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.roles.mapping import ROLE_FILE_META_SERVICES

FIXTURE_ROLE = "svc-virt-alpha"
FIXTURE_DEVICES = ["/dev/kvm", "/dev/vhost-vsock"]
PRINTER = "utils.roles.devices"
DEPLOY_PACKAGE = "cli.administration.deploy.development.deploy.devices"
STOCK_RUNNER = """
import importlib.abc, runpy, sys
ALLOWED = set(sys.stdlib_module_names) | {"__main__", "yaml", "_yaml", "utils"}
class Stock(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name.split(".")[0] not in ALLOWED:
            raise ModuleNotFoundError(f"stock runner has no {name}", name=name)
        return None
for name in [m for m in sys.modules if m.split(".")[0] not in ALLOWED]:
    del sys.modules[name]
sys.meta_path.insert(0, Stock())
sys.path.insert(0, sys.argv[1])
module = sys.argv[2]
sys.argv = [module, *sys.argv[3:]]
runpy.run_module(module, run_name="__main__", alter_sys=True)
"""


def _on_stock_runner(module: str, *args: str) -> subprocess.CompletedProcess:
    """Args:
        module: the module run as ``python -m``.
        args: its arguments.

    Returns:
        The finished run in an isolated interpreter that can import only the
        standard library, ``yaml`` and ``utils``, as the system python of a
        CI runner before any venv exists.
    """
    return subprocess.run(
        [sys.executable, "-I", "-c", STOCK_RUNNER, str(PROJECT_ROOT), module, *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )


class TestStockRunner(unittest.TestCase):
    def test_the_printer_runs_without_the_venv(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            meta = Path(tmp) / FIXTURE_ROLE / ROLE_FILE_META_SERVICES
            meta.parent.mkdir(parents=True)
            meta.write_text(
                f"alpha:\n  requires_devices: [{', '.join(FIXTURE_DEVICES)}]\n",
                encoding="utf-8",
            )
            done = _on_stock_runner(PRINTER, tmp, FIXTURE_ROLE)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(sorted(done.stdout.splitlines()), FIXTURE_DEVICES)

    def test_negative_control_the_deploy_package_needs_the_venv(self) -> None:
        done = _on_stock_runner(DEPLOY_PACKAGE)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("ModuleNotFoundError: stock runner has no", done.stderr)


if __name__ == "__main__":
    unittest.main()
