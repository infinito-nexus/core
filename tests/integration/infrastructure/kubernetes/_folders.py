from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from tests.utils.pod_image import PodImage

if TYPE_CHECKING:
    import unittest
    from collections.abc import Mapping

    _Case = unittest.TestCase
else:
    _Case = object

PROGRAM = Path(__file__).parent / "fixtures/start/writes.sh"


class FoldersCase(_Case):
    """Mix it into a ``unittest.TestCase``.

    Attributes:
        role: the role.
        reads: by service, the files of the image it needs in a folder its pod
            may write to.
    """

    role: ClassVar[str]
    reads: ClassVar[Mapping[str, tuple[str, ...]]]

    def _rights(self, service: str) -> tuple[str, ...]:
        """
        Args:
            service: a service of the role.

        Returns:
            The folders its pod may write to beside its volumes.
        """
        folders = PodImage(self, self.role, service, {}).rights
        self.assertTrue(folders, f"{self.role}/{service} declares no folder")
        return folders

    def _start(self, service: str, without: str) -> tuple[int, str]:
        """
        Args:
            service: a service of the role.
            without: a folder of ``rights`` that its pod does not get.

        Returns:
            How its program ended, and what it read.
        """
        needed = self.reads[service]
        folders = self._rights(service)
        files = dict.fromkeys(needed, "of the image\n")
        for folder in folders:
            files[f"{folder}/of-the-image"] = ""
        image = PodImage(self, self.role, service, files, without)
        command = ("sh", str(PROGRAM), *folders, *needed)
        done = image.run(command, "/", {}, None)
        return done.returncode, done.stdout

    def assert_each_service_starts_with_its_folders_only(self) -> None:
        for service, needed in self.reads.items():
            with self.subTest(service=service):
                expected = "of the image\n" * len(needed)
                self.assertEqual(self._start(service, ""), (0, expected))
            for folder in self._rights(service):
                with self.subTest(service=service, without=folder):
                    self.assertNotEqual(self._start(service, folder)[0], 0)
