from __future__ import annotations

import io
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = (
    PROJECT_ROOT / "roles/web-app-nextcloud/files/shell/utils/overlay_pinned_app.sh"
)
APP = "user_oidc"
BASE = "8.13.0"
INFO = "appinfo/info.xml"
MAPPER = "lib/Db/SessionMapper.php"
MIGRATION = "lib/Migration/Version081301Date20261201120000.php"
UNTOUCHED = "lib/Db/Session.php"


def _tar(files: dict[str, str]) -> bytes:
    """
    Args:
      files: member path relative to the app root mapped to its text content.

    Returns:
      An uncompressed tar holding each file at its path.
    """
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for name, content in files.items():
            data = content.encode()
            member = tarfile.TarInfo(name)
            member.size = len(data)
            tar.addfile(member, io.BytesIO(data))
    return buffer.getvalue()


def _tree(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): path.read_text()  # nocheck: cache-read
        for path in sorted(root.rglob("*"))  # nocheck: project-walk
        if path.is_file()
    }


OVERLAY = {MAPPER: "fixed mapper", MIGRATION: "new migration"}


class TestOverlayPinnedApp(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.apps = Path(self._tmp.name) / "custom_apps"
        self.live = self.apps / APP
        self._install(BASE)

    def tearDown(self):
        self._tmp.cleanup()

    def _install(self, version: str) -> None:
        for name, content in {
            INFO: f"<info>\n\t<version>{version}</version>\n</info>",
            MAPPER: "release mapper",
            UNTOUCHED: "release session",
        }.items():
            (self.live / name).parent.mkdir(parents=True, exist_ok=True)
            (self.live / name).write_text(content)

    def _run(self, files: dict[str, str]) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["sh", str(SCRIPT), str(self.apps), APP, BASE],
            input=_tar(files),
            capture_output=True,
            check=False,
        )

    def test_the_overlay_replaces_and_adds_its_files(self):
        result = self._run(OVERLAY)
        self.assertEqual(result.returncode, 0, result.stderr)
        tree = _tree(self.live)
        self.assertEqual(tree[MAPPER], OVERLAY[MAPPER])
        self.assertEqual(tree[MIGRATION], OVERLAY[MIGRATION])
        self.assertEqual(tree[UNTOUCHED], "release session")

    def test_each_changed_file_is_reported(self):
        stdout = self._run(OVERLAY).stdout.decode()
        self.assertEqual(
            stdout.splitlines(), [f"[CHANGED] {MAPPER}", f"[CHANGED] {MIGRATION}"]
        )

    def test_a_second_run_reports_no_change(self):
        self._run(OVERLAY)
        result = self._run(OVERLAY)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(b"[CHANGED]", result.stdout)

    def test_another_release_is_refused_and_left_untouched(self):
        self._install("8.14.0")
        before = _tree(self.live)
        result = self._run(OVERLAY)
        self.assertEqual(result.returncode, 3)
        self.assertIn(b"[VERSION] 8.14.0", result.stderr)
        self.assertEqual(_tree(self.live), before)

    def test_a_missing_app_is_refused(self):
        (self.live / INFO).unlink()
        result = self._run(OVERLAY)
        self.assertEqual(result.returncode, 3)
        self.assertIn(b"[VERSION] none", result.stderr)

    def test_a_corrupt_tar_fails_and_keeps_the_release(self):
        before = _tree(self.live)
        result = subprocess.run(
            ["sh", str(SCRIPT), str(self.apps), APP, BASE],
            input=b"not a tarball",
            capture_output=True,
            check=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(_tree(self.live), before)

    def test_the_apps_directory_holds_only_the_app_afterwards(self):
        self._run(OVERLAY)
        self.assertEqual(sorted(p.name for p in self.apps.iterdir()), [APP])

    def test_leftovers_of_an_interrupted_run_never_reach_the_app(self):
        leftover = self.apps / f".{APP}.overlay/lib/Db/Former.php"
        leftover.parent.mkdir(parents=True)
        leftover.write_text("a file of the former overlay")
        result = self._run(OVERLAY)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("lib/Db/Former.php", _tree(self.live))


if __name__ == "__main__":
    unittest.main()
