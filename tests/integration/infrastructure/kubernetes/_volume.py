from __future__ import annotations

import os
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any, ClassVar

from tests.utils.unprivileged import NOBODY

from . import _render
from ._pod_tasks import FIXTURES, settings

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence


class VolumeCase:
    """Run a script in a volume whose root belongs to another user, as in a pod.

    Attributes:
        role: the role whose environment the script finds.
        variables: what the test puts in place of variables of the role.
    """

    role: ClassVar[str]
    variables: ClassVar[Mapping[str, Any]] = {}

    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        self.root.chmod(0o755)
        self.volume = self.root / "volume"
        self.volume.mkdir()
        self.volume.chmod(0o777)
        tools = self.root / "tools"
        tools.mkdir()
        (tools / "tar").symlink_to(FIXTURES / "tar.sh")
        self.env = {
            "IMAGE_PATH": os.environ["PATH"],
            "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        }
        template = _render.ROLES / self.role / "templates" / "env.j2"
        if template.is_file():
            self.env |= settings(self.role, self.variables)

    def enter(self, command: Sequence[str], script: str = "", **variables: str) -> str:
        """
        Args:
            command: what the user of the pod runs, with the tools of the image.
            script: its standard input.
            variables: what it finds in its environment beside that of the role.

        Returns:
            What it printed after it succeeded.
        """
        done = subprocess.run(
            command,
            input=script,
            cwd=self.volume,
            env={**self.env, **variables},
            user=NOBODY,
            group=NOBODY,
            extra_groups=[],
            capture_output=True,
            text=True,
            check=False,
            timeout=60,
        )
        self.assertEqual(0, done.returncode, done.stderr)
        return done.stdout
