from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

RELATIVE = Path("scripts", "github", "custom_roles", "verify")
SCRIPTS = PROJECT_ROOT / RELATIVE
RECORDER = (
    '#!/usr/bin/env bash\nprintf \'%s %s\\n\' "$(basename "$0")" "$*" >>"${CALLS}"\n'
)
FAILER = "#!/usr/bin/env bash\nexit 7\n"


class Checkout:
    """
    Args:
        test: the test case whose cleanup removes the scratch tree.
    """

    def __init__(self, test) -> None:
        scratch = tempfile.TemporaryDirectory()
        test.addCleanup(scratch.cleanup)
        self.base = Path(scratch.name)
        self.root = self.base / "core"
        shutil.copytree(SCRIPTS, self.root / RELATIVE)
        (self.root / "roles").mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.calls = self.base / "calls"
        self.calls.touch()

    def stub(self, relative: str, body: str) -> Path:
        """
        Args:
            relative: path below the checkout root, or ``bin/<name>`` for a
                command on PATH.
            body: the stub's script.
        """
        path = (
            self.base / relative
            if relative.startswith("bin/")
            else self.root / relative
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(body, encoding="utf-8")
        path.chmod(0o755)
        return path

    def run(self, script: str, *args: str, **env: str) -> subprocess.CompletedProcess:
        """
        Args:
            script: the file name under scripts/github/custom_roles/verify.
            args: the script's arguments.
            env: extra environment variables.
        """
        return subprocess.run(
            [
                "bash",
                str(self.root / RELATIVE / script),
                *args,
            ],
            env={
                "PATH": f"{self.bin}:{os.environ['PATH']}",
                "HOME": str(self.base),
                "LC_ALL": "C",
                "CALLS": str(self.calls),
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def recorded(self) -> list[str]:
        """
        Returns:
            One ``<command> <arguments>`` line per stub call, in call order.
        """
        text = self.calls.read_text(encoding="utf-8")  # nocheck: cache-read
        return text.splitlines()
