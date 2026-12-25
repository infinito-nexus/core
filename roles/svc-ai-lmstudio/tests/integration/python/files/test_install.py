from __future__ import annotations

import hashlib
import io
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/svc-ai-lmstudio/files/shell/install.sh"
FIXTURES = Path(__file__).parent / "fixtures"
APP = "/app"
DOWNLOAD = "/tmp/llmster"
VERSION = "0.0.25-1"
X64 = "linux-x64"
MACHINES = {"x86_64": X64, "aarch64": "linux-arm64"}
BACKENDS = ".bundle/bin/extensions/backends"
CPU_ENGINE = f"{BACKENDS}/llama.cpp-linux-x86_64-avx2-2.1.0"
GPU_ENGINES = tuple(
    f"{BACKENDS}/llama.cpp-linux-x86_64-{gpu}-2.1.0"
    for gpu in ("nvidia-cuda-avx2", "vulkan-avx2")
)
PROGRAMS = ("llmster", ".bundle/lms")


class TestInstall(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = read_text(str(SCRIPT))
        for literal in (APP, DOWNLOAD):
            self.assertIn(literal, source)
        self.app = self.root / "image"
        self.downloads = self.root / "downloads"
        self.releases = self.root / "releases"
        bin_dir = self.root / "bin"
        for folder in (self.app, self.downloads, self.releases, bin_dir):
            folder.mkdir()
        self.script = self.root / SCRIPT.name
        self.script.write_text(
            source.replace(APP, str(self.app)).replace(
                DOWNLOAD, str(self.downloads / "llmster")
            )
        )
        for name in ("curl", "uname"):
            (bin_dir / name).symlink_to(FIXTURES / f"{name}.sh")
        self.log = self.root / "downloads.log"
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_RELEASES": str(self.releases),
            "STUB_MACHINE": "x86_64",
        }

    def publish(self, platform: str, *files: str) -> Path:
        """
        Args:
            platform: the platform the release is built for.
            files: the files it ships.

        Returns:
            The published archive, with its checksum beside it.
        """
        archive = self.releases / f"{VERSION}-{platform}.full.tar.gz"
        with tarfile.open(archive, "w:gz") as tar:
            for name in files:
                member = tarfile.TarInfo(name)
                member.mode = 0o755 if name in PROGRAMS else 0o644
                member.size = len(platform)
                tar.addfile(member, io.BytesIO(platform.encode()))
        digest = hashlib.sha512(
            archive.read_bytes()  # nocheck: cache-read tempdir
        ).hexdigest()
        (self.releases / f"{VERSION}-{platform}.full.sha512").write_text(digest)
        return archive

    def install(self, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.script), VERSION],
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def test_each_machine_gets_the_release_built_for_it(self) -> None:
        for platform in MACHINES.values():
            self.publish(platform, *PROGRAMS, f"{CPU_ENGINE}/engine")
        for machine, platform in MACHINES.items():
            with self.subTest(machine=machine):
                installed = self.install(STUB_MACHINE=machine)
                self.assertEqual(installed.returncode, 0, installed.stderr)
                llmster = self.app / "llmster"
                self.assertEqual(
                    llmster.read_text(),  # nocheck: cache-read tempdir
                    platform,
                )

    def test_a_machine_without_a_release_downloads_nothing(self) -> None:
        refused = self.install(STUB_MACHINE="riscv64")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("riscv64", refused.stderr)
        self.assertFalse(self.log.exists())

    def test_an_archive_off_its_checksum_is_not_unpacked(self) -> None:
        archive = self.publish(X64, *PROGRAMS, f"{CPU_ENGINE}/engine")
        archive.write_bytes(
            archive.read_bytes() + b"\0"  # nocheck: cache-read tempdir
        )
        self.assertNotEqual(self.install().returncode, 0)
        self.assertEqual(list(self.app.iterdir()), [])

    def test_only_the_cpu_engine_stays_in_the_image(self) -> None:
        self.publish(
            X64,
            *PROGRAMS,
            f"{CPU_ENGINE}/engine",
            *(f"{engine}/engine" for engine in GPU_ENGINES),
            f"{BACKENDS}/vendor/linux-cuda/libcuda.so",
            ".bundle/bin/extensions/frameworks/python/python3",
        )
        installed = self.install()
        self.assertEqual(installed.returncode, 0, installed.stderr)
        shipped = sorted(
            path.relative_to(self.app).as_posix()
            for path in self.app.rglob("*")  # nocheck: project-walk tempdir
            if path.is_file()
        )
        self.assertEqual(shipped, sorted((*PROGRAMS, f"{CPU_ENGINE}/engine")))
        self.assertEqual(list(self.downloads.iterdir()), [])

    def test_a_release_with_gpu_engines_alone_fails_the_build(self) -> None:
        self.publish(X64, *PROGRAMS, *(f"{engine}/engine" for engine in GPU_ENGINES))
        installed = self.install()
        self.assertNotEqual(installed.returncode, 0)
        self.assertIn("no llama.cpp engine", installed.stderr)

    def test_a_release_without_one_of_its_programs_fails_the_build(self) -> None:
        for missing in PROGRAMS:
            with self.subTest(missing=missing):
                (self.app / missing).unlink(missing_ok=True)
                shipped = [name for name in PROGRAMS if name != missing]
                self.publish(X64, *shipped, f"{CPU_ENGINE}/engine")
                self.assertNotEqual(self.install().returncode, 0)


if __name__ == "__main__":
    unittest.main()
