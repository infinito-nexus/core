"""``make compose-deploy bundles=`` deploys the whole bundle, or the part ``apps=`` names.

The router and the two bundle scripts run from a copy whose ``selection.sh``
is a stub, so the test sees what a deploy would receive and deploys nothing.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT
from utils.inventory.bundle_apps import resolve

DEPLOY = Path("scripts") / "tests" / "deploy" / "local" / "deploy"
SCRIPTS = ("main.sh", "bundles/fresh.sh", "bundles/update.sh")
STUB = Path(__file__).parent / "fixtures" / "selection.sh"
MODES = {"initialize": "reinstall", "update": "update"}
BUNDLE = "agents"


class TestBundles(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.checkout = Path(tmp.name)
        self.deploy = self.checkout / DEPLOY
        for script in SCRIPTS:
            target = self.deploy / script
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(PROJECT_ROOT / DEPLOY / script, target)
        for verb in MODES.values():
            stub = self.deploy / "apps" / verb / "selection.sh"
            stub.parent.mkdir(parents=True)
            shutil.copy2(STUB, stub)

    def _run(self, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.deploy / "main.sh")],
            env={
                "PATH": os.environ["PATH"],
                "PYTHON": sys.executable,
                "PYTHONPATH": str(PROJECT_ROOT),
                "bundles": BUNDLE,
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_a_bundle_alone_deploys_all_of_its_apps(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                done = self._run(mode=mode)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(
                    f"selection apps={','.join(resolve([BUNDLE]))} bundles={BUNDLE}\n",
                    done.stdout,
                )

    def test_apps_deploys_only_that_part_and_keeps_the_bundle(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                done = self._run(mode=mode, apps="web-app-zammad,web-app-gitea")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(
                    f"selection apps=web-app-gitea,web-app-zammad bundles={BUNDLE}\n",
                    done.stdout,
                )

    def test_an_app_outside_the_bundle_deploys_nothing(self) -> None:
        for mode in MODES:
            with self.subTest(mode=mode):
                done = self._run(mode=mode, apps="web-app-gitea,web-app-moodle")
                self.assertEqual(done.returncode, 2, done.stdout)
                self.assertIn("not in the bundles: web-app-moodle", done.stderr)
                self.assertNotIn("selection apps=", done.stdout)

    def test_a_refused_selection_keeps_the_note_of_the_torn_down_stack(self) -> None:
        marker = self.checkout / ".stack-torn-down"
        for apps, code, stays in (
            ("web-app-moodle", 2, True),
            ("web-app-gitea", 0, False),
        ):
            with self.subTest(apps=apps):
                marker.write_text("torn down\n")
                done = self._run(mode="reinstall", apps=apps)
                self.assertEqual(done.returncode, code, done.stderr)
                self.assertEqual(marker.is_file(), stays)


if __name__ == "__main__":
    unittest.main()
