from __future__ import annotations

import hashlib
import importlib
import io
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from typing import TYPE_CHECKING

from utils.cache.files import read_text
from utils.github.variant.pools import ARCHITECTURES

from ..._fake_opentofu_build import (  # noqa: TID252  the hyphenated role dir admits no absolute import
    BUILD,
    Build,
)

if TYPE_CHECKING:
    from pathlib import Path

RUNNER = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.test_runner_build"
).RUNNER
RUNNABLE = b"#!/bin/sh\nexit 0\n"


class TestMirrorPlatform(unittest.TestCase):
    def setUp(self) -> None:
        self.build = Build(RUNNER["opentofu_version"])
        self.addCleanup(self.build.close)

    def test_the_mirror_fetches_the_providers_of_the_given_platform(self) -> None:
        for arch in ARCHITECTURES:
            with self.subTest(arch=arch):
                result = self.build.run(
                    "mirror", str(self.build.opentofu), f"linux_{arch}"
                )
                self.assertEqual(result.returncode, 0, result.stderr)
                mirrors = [
                    call["argv"]
                    for call in self.build.calls()
                    if call["argv"][:2] == ["providers", "mirror"]
                ]
                self.assertTrue(mirrors)
                for argv in mirrors:
                    self.assertIn(f"-platform=linux_{arch}", argv)
                    self.assertFalse(
                        any(
                            a.startswith("-platform=")
                            and a != f"-platform=linux_{arch}"
                            for a in argv
                        )
                    )

    def test_negative_control_a_mirror_without_a_platform_is_refused(self) -> None:
        for platform in ((), ("",), ("amd64",)):
            with self.subTest(platform=platform):
                result = self.build.run("mirror", str(self.build.opentofu), *platform)
                self.assertEqual(result.returncode, 2, result.stderr)

    def test_a_config_that_names_no_single_mirror_downloads_nothing(self) -> None:
        tofurc = self.build.opentofu / "tofurc"
        single = read_text(str(tofurc))
        for case, text in {"two": single + single, "none": ""}.items():
            with self.subTest(mirrors=case):
                tofurc.write_text(text, encoding="utf-8")
                result = self.build.run(
                    "mirror", str(self.build.opentofu), "linux_amd64"
                )
                self.assertIn("names no single mirror path", result.stderr)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertEqual(self.build.calls(), [])


class TestInstall(unittest.TestCase):
    def setUp(self) -> None:
        self.build = Build(RUNNER["opentofu_version"])
        self.addCleanup(self.build.close)

    def release(self, name: str, members: tuple[str, ...]) -> tuple[Path, str]:
        """Args:
            name: the file name of the release.
            members: the paths of the runnable files it holds.

        Returns:
            ``(path, sha256)`` of the release.
        """
        path = self.build.directory / name
        with tarfile.open(path, "w:gz") as archive:
            for member in members:
                info = tarfile.TarInfo(member)
                info.size, info.mode = len(RUNNABLE), 0o755
                archive.addfile(info, io.BytesIO(RUNNABLE))
        content = path.read_bytes()  # nocheck: cache-read tempdir
        return path, hashlib.sha256(content).hexdigest()

    def test_a_verified_release_without_exactly_one_binary_installs_none(self) -> None:
        binary = self.build.prefix() / "bin" / "tofu"
        for case, name, members, refusal in (
            ("no binary", "none.tar.gz", ("bin/other",), "holds no single tofu"),
            (
                "two binaries",
                "two.tar.gz",
                ("one/tofu", "two/tofu"),
                "holds no single tofu",
            ),
            ("no known format", "tofu.zip", ("tofu",), "is no .tar.gz or .AppImage"),
        ):
            with self.subTest(case):
                binary.unlink(missing_ok=True)
                archive, digest = self.release(name, members)
                result = self.build.run("install", str(archive), digest, str(binary))
                self.assertIn(refusal, result.stderr)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertFalse(binary.exists(), f"{name} installed a binary")


class TestRuntime(unittest.TestCase):
    def test_a_base_image_without_a_known_package_manager_fails_the_build(self) -> None:
        with tempfile.TemporaryDirectory() as empty:
            result = subprocess.run(
                [shutil.which("bash"), str(BUILD), "runtime"],
                env={"PATH": empty},
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertIn("needs dnf, apt-get or pacman", result.stderr)
        self.assertNotEqual(result.returncode, 0, "the build went on without packages")


if __name__ == "__main__":
    unittest.main()
