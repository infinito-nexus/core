"""Where Ruby puts its temporary files in the pod of a role."""

from __future__ import annotations

import shutil
import unittest
from typing import TYPE_CHECKING, ClassVar

from tests.utils.pod_image import PodImage
from utils.kubernetes.compose import parse_env_file
from utils.modes import KUBERNETES

from ._render import templated

if TYPE_CHECKING:
    from collections.abc import Mapping

    _Case = unittest.TestCase
else:
    _Case = object

ENV = "templates/env.j2"
ASK = (
    "ruby",
    "-rtempfile",
    "-e",
    "Tempfile.create('upload') { |file| puts file.path }",
)


@unittest.skipUnless(shutil.which("ruby"), "ruby is required")
class RubyTmpdirCase(_Case):
    """
    Args:
        role: the role.
        services: its services that run Ruby with ``templates/env.j2``.
        home: the folder they start in.
        files: files of the image below the folders that ``rights`` fills.
    """

    role: ClassVar[str]
    services: ClassVar[tuple[str, ...]]
    home: ClassVar[str]
    files: ClassVar[Mapping[str, str]]

    def assert_ruby_writes_into_the_folder_of_the_pod(self) -> None:
        given = parse_env_file(templated(self.role, ENV, KUBERNETES), ENV)
        for service in self.services:
            with self.subTest(service):
                image = PodImage(self, self.role, service, self.files)
                inside = f"{image.root}{given['TMPDIR']}"
                done = image.run(ASK, self.home, {"TMPDIR": inside}, None)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertTrue(done.stdout.startswith(f"{inside}/"), done.stdout)
                self.assertNotIn("world-writable", done.stderr)
