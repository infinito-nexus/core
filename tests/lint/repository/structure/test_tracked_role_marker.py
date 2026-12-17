from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.roles.custom import MARKER_FILE, MARKER_HEADER

from . import PROJECT_ROOT

_ENV = {
    **{key: value for key, value in os.environ.items() if not key.startswith("GIT_")},
    "GIT_CONFIG_GLOBAL": os.devnull,
}


def tracked_markers(checkout: Path) -> list[str]:
    """Args:
        checkout: a Git checkout.

    Returns:
        Every tracked ``roles/<role>/`` marker file, sorted.
    """
    listed = subprocess.run(
        [
            "git",
            "-c",
            "safe.directory=*",
            "ls-files",
            "-z",
            "--",
            f"roles/*/{MARKER_FILE}",
        ],
        cwd=checkout,
        env=_ENV,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return sorted(path for path in listed.split("\0") if path and path.count("/") == 2)


@unittest.skipUnless(shutil.which("git"), "git is required for this test")
class TestNoTrackedRoleCarriesTheMarker(unittest.TestCase):
    def test_no_tracked_role_directory_carries_the_marker(self) -> None:
        found = tracked_markers(PROJECT_ROOT)
        self.assertEqual(
            [],
            found,
            f"A committed role must not carry {MARKER_FILE}; the next roles-clean "
            f"would delete it. Remove the file from Git: git rm --cached {' '.join(found)}",
        )

    def test_a_tracked_marker_is_found(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        checkout = Path(tmp.name)
        role = checkout / "roles" / "web-app-demo"
        role.mkdir(parents=True)
        (role / MARKER_FILE).write_text(
            f"{MARKER_HEADER}\ndirectory: web-app-demo\n", encoding="utf-8"
        )
        (checkout / "roles" / "web-app-plain").mkdir()
        (checkout / "roles" / "web-app-plain" / "README.md").write_text(
            "plain\n", encoding="utf-8"
        )
        subprocess.run(["git", "init", "--quiet"], cwd=checkout, env=_ENV, check=True)
        subprocess.run(["git", "add", "--all"], cwd=checkout, env=_ENV, check=True)
        self.assertEqual(
            [f"roles/web-app-demo/{MARKER_FILE}"], tracked_markers(checkout)
        )


if __name__ == "__main__":
    unittest.main()
