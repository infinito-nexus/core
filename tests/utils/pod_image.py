from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.kubernetes.rights import declared_rights
from utils.kubernetes.steps import step_program
from utils.kubernetes.storage import COPY
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VOLUMES

if TYPE_CHECKING:
    import unittest
    from collections.abc import Mapping, Sequence


NOT_IN_A_POD = "{{ not IS_KUBERNETES_MODE }}"


def volumes_of(role: str, service: str) -> list[str]:
    """
    Args:
        role: the role whose ``meta`` names the volumes.
        service: the service that mounts them.

    Returns:
        The folders of the service that lie on a volume.
    """
    file = PROJECT_ROOT / "roles" / role / ROLE_FILE_META_VOLUMES
    volumes = load_yaml(str(file)) if file.is_file() else {}
    return [
        mount["target"]
        for volume in volumes.values()
        if volume["type"] == "volume"
        for mount in volume.get("mounts", ())
        if mount["service"] == service and mount.get("when") != NOT_IN_A_POD
    ]


class PodImage:
    """An image as a pod sees it: read-only but for its volumes and ``rights``.

    Args:
        case: the running test, which cleans up.
        role: the role whose ``meta`` names the rights and the volumes.
        service: the service of the role.
        files: the files of the image, by their path from ``/``.
        without: a folder of ``rights`` that the pod does not get.
    """

    def __init__(
        self,
        case: unittest.TestCase,
        role: str,
        service: str,
        files: Mapping[str, str],
        without: str = "",
    ) -> None:
        scratch = tempfile.TemporaryDirectory()
        case.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name, "image")
        for path, text in files.items():
            file = self.root / path.strip("/")
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)
            file.chmod(0o755 if text.startswith("#!") else 0o644)
        declared = load_yaml_any(
            str(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES)
        )
        rights = declared_rights(role, declared)[service]
        self.rights = (*rights.writable, *rights.filled)
        copied = {*rights.filled, *volumes_of(role, service)}
        self._seal(
            case,
            [
                self._open(folder, folder in copied, folder in rights.filled)
                for folder in {*self.rights, *copied} - {without}
            ],
        )

    def _seal(self, case: unittest.TestCase, opened: Sequence[Path]) -> None:
        """
        Args:
            case: the running test, which gets the old modes back.
            opened: the folders that stay writable.
        """
        found = self.root.rglob("*")  # nocheck: project-walk  the fixture tempdir
        for path in [self.root, *found]:
            if any(path.is_relative_to(at) for at in opened):
                continue
            mode = path.stat().st_mode & 0o777
            path.chmod(mode & 0o555)
            case.addCleanup(path.chmod, mode)

    def _open(self, folder: str, copied: bool, made: bool) -> Path:
        """
        Args:
            folder: a path of the image.
            copied: whether it starts with the files of the image.
            made: whether the step that copies them makes the folder.

        Returns:
            The folder that the pod mounts over it.
        """
        at = self.root / folder.strip("/")
        at.mkdir(parents=True, exist_ok=True)
        fresh = Path(tempfile.mkdtemp(dir=self.root.parent), COPY)
        if not made:
            fresh.mkdir()
            fresh.chmod(0o777)
        if copied:
            subprocess.run(
                ["sh", "-c", step_program("fill_volumes.sh"), "sh", at, fresh],
                check=True,
            )
        shutil.rmtree(at)
        fresh.rename(at)
        return at

    def run(
        self,
        command: Sequence[str],
        folder: str,
        env: Mapping[str, str],
        tools: Path | None,
    ) -> subprocess.CompletedProcess[str]:
        """
        Args:
            command: what the container starts.
            folder: its working directory in the image.
            env: its environment, beside ``IMAGE``, the folder that stands for ``/``.
            tools: a folder with programs that stand in for those of the image.

        Returns:
            The finished command.
        """
        path = [str(tools)] if tools else []
        return subprocess.run(
            command,
            cwd=self.root / folder.strip("/"),
            env={
                "PATH": os.pathsep.join([*path, os.environ["PATH"]]),
                "IMAGE": str(self.root),
                **env,
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
