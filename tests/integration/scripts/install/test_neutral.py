from __future__ import annotations

import shutil
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

NEUTRAL = PROJECT_ROOT / "scripts" / "install" / "neutral.sh"
CHANGELOG = "packaging/debian/changelog"
CONTROL = "packaging/debian/control"
PKGBUILD = "packaging/arch/PKGBUILD"
PYPROJECT = "pyproject.toml"
SPEC = "packaging/fedora/infinito-nexus.spec"
NEXT_CHANGELOG_ENTRY = (
    "infinito-nexus (99.1.2-1) unstable; urgency=medium\n\n"
    "  * A text of the next release.\n\n"
    " -- {maintainer}  Mon, 03 Jan 2028 10:11:12 +0000\n\n"
)
NEXT_SPEC_ENTRY = "%changelog\n* Mon Jan 03 2028 A Name <name@example.org> - 99.1.2-1\n- A text of the next release.\n\n"


class TestNeutralVersion(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.version = tomllib.loads(read_text(str(PROJECT_ROOT / PYPROJECT)))[
            "project"
        ]["version"]

    def _release(self, name: str) -> Path:
        """
        Args:
            name: folder of the copy below the test folder.

        Returns:
            The folder that holds the copy.
        """
        release = self.root / name
        release.mkdir()
        shutil.copy2(PROJECT_ROOT / PYPROJECT, release / PYPROJECT)
        shutil.copytree(PROJECT_ROOT / "packaging", release / "packaging")
        return release

    def _next_release(self) -> Path:
        release = self._release("next")
        for rel in (PYPROJECT, PKGBUILD, SPEC):
            self._replace(release / rel, self.version, "99.1.2")
        changelog = release / CHANGELOG
        text = changelog.read_text()  # nocheck: cache-read  tempdir copy
        maintainer = text.split("\n -- ", 1)[1].split("  ", 1)[0]
        changelog.write_text(NEXT_CHANGELOG_ENTRY.format(maintainer=maintainer) + text)
        self._replace(release / SPEC, "%changelog\n", NEXT_SPEC_ENTRY)
        return release

    def _replace(self, path: Path, old: str, new: str) -> None:
        text = path.read_text()  # nocheck: cache-read  tempdir copy the test edits
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1))

    def _neutral(self, release: Path) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["bash", str(NEUTRAL), str(release), str(self._output(release))],
            capture_output=True,
            text=True,
            check=False,
        )

    def _output(self, release: Path) -> Path:
        return self.root / f"{release.name}-neutral"

    def _files(self, release: Path) -> dict[str, tuple[int, bytes]]:
        done = self._neutral(release)
        self.assertEqual(done.returncode, 0, done.stderr)
        output = self._output(release)
        return {
            path.relative_to(output).as_posix(): (
                path.stat().st_mode,
                path.read_bytes(),  # nocheck: cache-read  tempdir output
            )
            for path in output.rglob("*")  # nocheck: project-walk  tempdir output
            if path.is_file()
        }

    def test_a_new_version_yields_the_same_files(self) -> None:
        self.assertEqual(
            self._files(self._release("current")), self._files(self._next_release())
        )

    def test_a_new_dependency_yields_other_files(self) -> None:
        current = self._files(self._release("current"))
        changes = (
            (PYPROJECT, 'requires-python = "', 'requires-python = "!=3.99.*,'),
            (CONTROL, "ca-certificates", "ca-certificates, some-new-package"),
            (PKGBUILD, "depends=(", "depends=(\n  'some-new-package'"),
            (SPEC, "Requires:       bash", "Requires:       some-new-package"),
        )
        for index, (rel, old, new) in enumerate(changes):
            with self.subTest(file=rel):
                release = self._release(f"changed-{index}")
                self._replace(release / rel, old, new)
                changed = self._files(release)
                self.assertEqual(
                    [name for name in current if current[name] != changed[name]], [rel]
                )

    def test_every_file_of_a_release_is_kept(self) -> None:
        release = self._release("current")
        kept = set(self._files(release))
        self.assertEqual(
            kept,
            {
                path.relative_to(release).as_posix()
                for path in release.rglob("*")  # nocheck: project-walk  tempdir copy
                if path.is_file()
            },
        )

    def test_a_missing_or_doubled_version_is_refused(self) -> None:
        lines = {
            PYPROJECT: f'version = "{self.version}"\n',
            PKGBUILD: f"pkgver={self.version}\n",
            SPEC: f"Version:        {self.version}\n",
        }
        for index, (rel, line) in enumerate(lines.items()):
            for label, replacement in (("missing", ""), ("doubled", line * 2)):
                with self.subTest(file=rel, version=label):
                    release = self._release(f"{label}-{index}")
                    self._replace(release / rel, line, replacement)
                    done = self._neutral(release)
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn(rel, done.stderr)

    def test_a_changelog_without_a_package_version_is_refused(self) -> None:
        release = self._release("headless")
        self._replace(release / CHANGELOG, "infinito-nexus (", "infinito-nexus ")
        done = self._neutral(release)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(CHANGELOG, done.stderr)

    @unittest.skipUnless(shutil.which("dpkg-parsechangelog"), "needs dpkg-dev")
    def test_debian_tools_read_the_neutral_changelog(self) -> None:
        release = self._release("current")
        self._files(release)
        done = subprocess.run(
            [
                "dpkg-parsechangelog",
                "--all",
                "-l",
                str(self._output(release) / CHANGELOG),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertNotIn(self.version, done.stdout)


if __name__ == "__main__":
    unittest.main()
