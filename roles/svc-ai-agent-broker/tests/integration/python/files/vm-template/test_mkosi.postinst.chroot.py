from __future__ import annotations  # noqa: N999

import hashlib
import io
import os
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = (
    PROJECT_ROOT
    / "roles/svc-ai-agent-broker/files/shell/vm-template/mkosi.postinst.chroot.sh"
)
FIXTURES = Path(__file__).parent / "fixtures"
PROGRAMS = "/usr/local/bin"
REGISTRY = "https://registry.example.org"
CLAUDE = "@anthropic-ai/claude-code/-/claude-code-1.2.3.tgz"
CODEX = "@openai/codex/-/codex-4.5.6.tgz"
ACT = "nektos/act/releases/download/v0.2.80/act_Linux_x86_64.tar.gz"
TAMPERED = b"tampered\n"


class TestPostinst(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        source = read_text(str(SCRIPT))
        self.assertIn(PROGRAMS, source)
        self.programs = self.root / "programs"
        self.published = self.root / "published"
        bin_dir = self.root / "bin"
        for folder in (self.programs, self.published, bin_dir):
            folder.mkdir()
        self.script = self.root / SCRIPT.name
        self.script.write_text(source.replace(PROGRAMS, str(self.programs)))
        for name in ("curl", "npm"):
            (bin_dir / name).symlink_to(FIXTURES / f"{name}.sh")
        self.log = self.root / "npm.log"
        self.log.touch()
        sums = {path: self.publish(path, path.encode()) for path in (CLAUDE, CODEX)}
        runtimes = ",".join(f"{sums[path]}:{REGISTRY}/{path}" for path in sums)
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(self.log),
            "STUB_PUBLISHED": str(self.published),
            "VM_DOWNLOAD_DIR": str(self.root / "downloads"),
            "VM_NPM_TARBALLS": runtimes,
            "VM_ACT_URL": f"{REGISTRY}/{ACT}",
            "VM_ACT_SHA256": self.publish(ACT, self.act_archive()),
            "VM_ACT_BINARY": "act",
        }

    def publish(self, path: str, content: bytes) -> str:
        """
        Args:
            path: the path of a file below the registry.
            content: what a download of it delivers.

        Returns:
            The sha256 the build pins the file to.
        """
        self.served(path).write_bytes(content)
        return hashlib.sha256(content).hexdigest()

    def served(self, path: str) -> Path:
        return self.published / path.rsplit("/", 1)[1]

    def act_archive(self) -> bytes:
        packed = io.BytesIO()
        with tarfile.open(fileobj=packed, mode="w:gz") as tar:
            for name in ("LICENSE", "README.md", "act"):
                tar.addfile(tarfile.TarInfo(name))
        return packed.getvalue()

    def install(self) -> int:
        return subprocess.run(
            ["sh", str(self.script)],
            env=self.env,
            capture_output=True,
            check=False,
        ).returncode

    def installed_runtimes(self) -> list[str]:
        return self.log.read_text().splitlines()  # nocheck: cache-read tempdir

    def installed_programs(self) -> list[str]:
        return [path.name for path in self.programs.iterdir()]

    def test_every_pinned_runtime_and_nothing_but_the_act_binary_is_installed(
        self,
    ) -> None:
        self.assertEqual(self.install(), 0)
        self.assertEqual(self.installed_runtimes(), [CLAUDE, CODEX])
        self.assertEqual(self.installed_programs(), ["act"])

    def test_a_later_runtime_off_its_sum_stops_the_build(self) -> None:
        self.served(CODEX).write_bytes(TAMPERED)
        self.assertNotEqual(self.install(), 0)
        self.assertEqual(self.installed_runtimes(), [CLAUDE])
        self.assertEqual(self.installed_programs(), [])

    def test_an_act_archive_off_its_sum_is_not_unpacked(self) -> None:
        self.env["VM_ACT_SHA256"] = hashlib.sha256(TAMPERED).hexdigest()
        self.assertNotEqual(self.install(), 0)
        self.assertEqual(self.installed_programs(), [])


if __name__ == "__main__":
    unittest.main()
