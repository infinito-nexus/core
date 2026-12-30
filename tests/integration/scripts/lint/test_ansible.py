# covers: scripts/lint/ansible.sh scripts/lint/ansible/stamp.sh scripts/lint/diff/files.sh utils/lint/ansible_lint.py
"""``scripts/lint/ansible.sh`` hands the verdict of every ansible-lint run on."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

COPIED = (
    "scripts/lint/ansible.sh",
    "scripts/lint/ansible/stamp.sh",
    "scripts/lint/diff/files.sh",
    "utils/__init__.py",
    "utils/annotations/__init__.py",
    "utils/annotations/message.py",
    "utils/lint/__init__.py",
    "utils/lint/ansible_lint.py",
)
CUSTOM_ROLE = "roles/web-app-cst-demo"
TOOLS = ("ansible-lint", "ansible-core")
PYTHON = f"#!{sys.executable}\n"
SHELL_SHIM = f"#!/bin/sh\n'''exec' {sys.executable} \"$0\" \"$@\"\n' '''\n"
GREEN = "0"
RED = "2"
RED_ON_CUSTOM_ROLES = "2 * bool(sys.argv[1:])"


class TestLintAnsible(unittest.TestCase):
    def setUp(self) -> None:
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.tree = base / "tree"
        self.bin = base / "bin"
        self.metadata = base / "metadata"
        self.bin.mkdir()
        for name in COPIED:
            self._write(self.tree / name, read_text(str(PROJECT_ROOT / name)))
        self._write(self.tree / "group_vars/all/demo.yml", "---\n")
        self._write(
            self.tree / "cli/administration/roles/list.py", f'print("{CUSTOM_ROLE}")\n'
        )
        for tool in TOOLS:
            self._write(
                self.metadata / f"{tool.replace('-', '_')}-1.0.dist-info/METADATA",
                f"Metadata-Version: 2.1\nName: {tool}\nVersion: 1.0\n",
            )
        self._write(self.bin / "ansible-playbook", "#!/bin/sh\nexit 0\n")
        (self.bin / "ansible-playbook").chmod(0o755)
        (self.bin / "python3").symlink_to(sys.executable)

    def _write(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    def _lint(self, shebang: str, status: str) -> tuple[int, list[str], bool]:
        """
        Args:
            shebang: the head of the ansible-lint console script.
            status: the Python expression it exits with.

        Returns:
            The exit status of the script, the arguments of each ansible-lint
            run, and whether the tree was recorded as linted green.
        """
        lint = self.bin / "ansible-lint"
        self._write(
            lint,
            f'{shebang}import sys\nprint("ran", sys.argv[1:])\nsys.exit({status})\n',
        )
        lint.chmod(0o755)
        env = {
            key: value
            for key, value in os.environ.items()
            if key not in ("BASH_ENV", "LINT_DIFF_FILES", "PYTHONHOME")
        }
        env.update(
            HOME=str(self.bin),
            PATH=f"{self.bin}{os.pathsep}{env['PATH']}",
            PYTHONPATH=str(self.metadata),
        )
        proc = subprocess.run(
            ["bash", str(self.tree / "scripts/lint/ansible.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        ran = [line for line in proc.stdout.splitlines() if line.startswith("ran ")]
        stamp = self.tree / "build/ansible-lint.stamp"
        return proc.returncode, ran, stamp.is_file()

    def test_the_verdict_of_each_run_decides(self) -> None:
        both = ["ran []", f"ran ['{CUSTOM_ROLE}']"]
        for shebang, status, expected in (
            (PYTHON, RED, (2, both[:1], False)),
            (PYTHON, RED_ON_CUSTOM_ROLES, (2, both, False)),
            (PYTHON, GREEN, (0, both, True)),
            (SHELL_SHIM, RED, (2, both[:1], False)),
            (SHELL_SHIM, RED_ON_CUSTOM_ROLES, (2, both, False)),
            (SHELL_SHIM, GREEN, (0, both, False)),
        ):
            with self.subTest(shebang=shebang, status=status):
                self.assertEqual(self._lint(shebang, status), expected)
                shutil.rmtree(self.tree / "build", ignore_errors=True)

    def test_without_the_launcher_ansible_lint_runs_on_its_own(self) -> None:
        (self.tree / "utils/lint/ansible_lint.py").unlink()
        both = ["ran []", f"ran ['{CUSTOM_ROLE}']"]
        self.assertEqual(self._lint(PYTHON, RED_ON_CUSTOM_ROLES), (2, both, False))
        self.assertEqual(self._lint(PYTHON, GREEN), (0, both, True))


if __name__ == "__main__":
    unittest.main()
