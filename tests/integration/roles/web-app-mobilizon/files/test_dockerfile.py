import importlib
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import read_text

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-mobilizon.files.test_dockerfile"
)
DOCKERFILE = _unit.DOCKERFILE
ERTS_LISTING = _unit.ERTS_LISTING
REMOVAL_HINT = _unit.REMOVAL_HINT
_instructions = _unit._instructions


def _guard(dockerfile: str) -> str:
    """Return the shell command of the RUN instruction that reads the erts version.

    Args:
      dockerfile: text of the Dockerfile.
    """
    (command,) = [
        line.removeprefix("RUN ")
        for line in _instructions(dockerfile)
        if line.startswith("RUN ") and ERTS_LISTING in line
    ]
    return command


def _run_guard(*erts_dirs: str) -> subprocess.CompletedProcess:
    """Run the guard against a root that holds the given erts directories.

    Args:
      erts_dirs: directory names to create in the root, e.g. ``erts-16.4.0.2``.
    """
    command = _guard(read_text(str(DOCKERFILE))).replace(
        ERTS_LISTING, 'ls -d "$0"/erts-*'
    )
    with tempfile.TemporaryDirectory() as root:
        for name in erts_dirs:
            Path(root, name).mkdir()
        return subprocess.run(
            ["sh", "-c", command, root], capture_output=True, text=True, check=False
        )


class TestErtsGuard(unittest.TestCase):
    def test_an_erts_without_the_signal_stack_fix_builds(self):
        for erts in ("erts-16.4.0.2", "erts-16.4.0.7", "erts-17.0.6"):
            with self.subTest(erts=erts):
                result = _run_guard(erts)
                self.assertEqual(result.returncode, 0, result.stderr)

    def test_an_erts_with_the_signal_stack_fix_fails_and_names_the_removal(self):
        for erts in ("erts-17.1", "erts-17.1.1", "erts-18.0"):
            with self.subTest(erts=erts):
                result = _run_guard(erts)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(REMOVAL_HINT, result.stderr)

    def test_an_unreadable_erts_layout_fails_without_the_removal_hint(self):
        for erts_dirs in ((), ("erts-16.4.0.2", "erts-17.1")):
            with self.subTest(erts_dirs=erts_dirs):
                result = _run_guard(*erts_dirs)
                self.assertNotEqual(result.returncode, 0)
                self.assertNotIn(REMOVAL_HINT, result.stderr)


if __name__ == "__main__":
    unittest.main()
