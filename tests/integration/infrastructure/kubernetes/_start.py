from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from tests.utils.pod_image import PodImage
from tests.utils.unprivileged import unprivileged
from utils.kubernetes.compose import parse_env_file
from utils.modes import KUBERNETES

from ._render import templated

if TYPE_CHECKING:
    import subprocess
    from collections.abc import Mapping, Sequence

WRITE_FILES = str(Path(__file__).with_name("fixtures") / "write_files.sh")


class StartCase:
    """Start one service as its pod does; mix it into a ``unittest.TestCase``.

    Attributes:
        role: the role.
        service: the service of the role.
        command: what its container starts.
        folder: the working directory in the image.
        files: the files of the image, by their path from ``/``.
        env: the template of the env file, empty for a service without one.
        tools: a folder with programs that stand in for those of the image.
    """

    role: ClassVar[str]
    service: ClassVar[str]
    command: ClassVar[Sequence[str]]
    folder: ClassVar[str] = "/"
    files: ClassVar[Mapping[str, str]] = {}
    env: ClassVar[str] = ""
    tools: ClassVar[Path | None] = None

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls.given = (
            parse_env_file(templated(cls.role, cls.env, KUBERNETES), cls.env)
            if cls.env
            else {}
        )

    def start(
        self, without: str = ""
    ) -> tuple[PodImage, subprocess.CompletedProcess[str]]:
        """
        Args:
            without: a folder of ``rights`` that the pod does not get.

        Returns:
            The image after the start, and the finished command.
        """
        image = PodImage(self, self.role, self.service, self.files, without)
        return image, image.run(self.command, self.folder, self.given, self.tools)

    @unprivileged
    def test_a_pod_without_one_of_its_folders_does_not_start(self) -> None:
        folders = PodImage(self, self.role, self.service, self.files).rights
        self.assertTrue(folders)
        for folder in folders:
            with self.subTest(folder):
                _, done = self.start(without=folder)
                self.assertNotEqual(done.returncode, 0)
                self.assertEqual(done.stdout, "")
