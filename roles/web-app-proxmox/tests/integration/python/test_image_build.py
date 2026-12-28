from __future__ import annotations

import hashlib
import importlib
import os
import re
import subprocess
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from utils.cache.files import iter_project_files

_unit = importlib.import_module(
    "roles.web-app-proxmox.tests.unit.python.test_image_build"
)
ANSWER = _unit.ANSWER
FAKE_HASH = _unit.FAKE_HASH
FIRST_BOOT = _unit.FIRST_BOOT
ISO_BYTES = _unit.ISO_BYTES
LAUNCHER = _unit.LAUNCHER
LAUNCHER_PATH = _unit.LAUNCHER_PATH
PLACEHOLDER = _unit.PLACEHOLDER
FAKES = Path(__file__).parent / "fixtures" / "image_build"


@dataclass
class Build:
    """Args:
    returncode: exit status of the launcher.
    stderr: what it died with.
    log: every call of a faked tool, one per line.
    answer: the answer file the assistant validated, "" when it never ran.
    base: the base disks the build kept.
    """

    returncode: int
    stderr: str
    log: str
    answer: str
    base: list[str]


def _share(root: Path, pin: str, answer: str = ANSWER) -> Path:
    share = root / "share"
    share.mkdir()
    (share / "iso.sha256").write_text(f"{pin}\n", encoding="utf-8")
    (share / "answer.toml").write_text(answer, encoding="utf-8")
    (share / "first-boot.sh").write_text(FIRST_BOOT, encoding="utf-8")
    return share


def _tools(root: Path) -> Path:
    tools = root / "bin"
    tools.mkdir()
    for path in iter_project_files(extensions=(".sh",)):
        fake = Path(path)
        if not fake.is_relative_to(FAKES):
            continue
        name = "-".join(fake.relative_to(FAKES).with_suffix("").parts)
        (tools / name).symlink_to(fake)
    return tools


def _read(path: Path) -> str:
    if not path.exists():
        return ""
    return path.read_text()  # nocheck: cache-read tempdir fixture


def run_build(script: str, iso: bytes, pin: str) -> Build:
    """Args:
        script: launcher script text.
        iso: bytes the faked download delivers.
        pin: SHA-256 the image pins.

    Returns:
        The outcome of ``build`` with every external tool faked.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        share = _share(root, pin)
        tools = _tools(root)
        (root / "installer.iso").write_bytes(iso)
        (root / "base").mkdir()
        (root / "launcher.sh").write_text(script, encoding="utf-8")
        result = subprocess.run(
            ["sh", str(root / "launcher.sh"), "build"],
            capture_output=True,
            text=True,
            check=False,
            env={
                "PATH": f"{tools}:{os.environ['PATH']}",
                "PROXMOX_LAUNCHER_SHARE": str(share),
                "PROXMOX_GUEST_BASE_DIR": str(root / "base"),
                "PROXMOX_ISO_URL": "https://enterprise.proxmox.com/iso/proxmox-ve_9.2-1.iso",
                "PROXMOX_GUEST_CPUS": "2",
                "PROXMOX_GUEST_MEMORY": "4g",
                "PROXMOX_GUEST_DISK": "64G",
                "PROXMOX_GUEST_ADDRESS": "10.0.2.15",
                "FAKE_ISO": str(root / "installer.iso"),
                "FAKE_LOG": str(root / "log"),
                "FAKE_ANSWER": str(root / "validated.toml"),
                "FAKE_DIR": str(root),
                "FAKE_HASH": FAKE_HASH,
            },
        )
        return Build(
            result.returncode,
            result.stderr,
            _read(root / "log"),
            _read(root / "validated.toml"),
            sorted(path.name for path in (root / "base").glob("base-*.qcow2")),
        )


class TestImageBuild(unittest.TestCase):
    PIN = hashlib.sha256(ISO_BYTES).hexdigest()

    def test_the_image_build_verifies_the_iso(self):
        good = run_build(LAUNCHER, ISO_BYTES, self.PIN)
        self.assertEqual(good.returncode, 0, good.stderr)
        self.assertEqual(len(good.base), 1)
        self.assertIn("prepare-iso", good.log)
        self.assertIn("--fetch-from iso", good.log)
        self.assertIn("--on-first-boot", good.log)
        bad = run_build(LAUNCHER, ISO_BYTES + b"tampered", self.PIN)
        self.assertNotEqual(bad.returncode, 0)
        self.assertIn("SHA-256", bad.stderr)
        self.assertNotIn("prepare-iso", bad.log)
        self.assertNotIn("qemu ", bad.log)
        self.assertEqual(bad.base, [])

    def test_negative_control_a_build_without_the_check_takes_a_tampered_iso(self):
        mutant = LAUNCHER.replace('\tverify_iso "$work/installer.iso"\n', "", 1)
        self.assertNotEqual(mutant, LAUNCHER)
        bad = run_build(mutant, ISO_BYTES + b"tampered", self.PIN)
        self.assertIn("prepare-iso", bad.log)

    def test_the_answer_file_holds_no_deploy_value(self):
        self.assertEqual(_unit.answer_findings(ANSWER), [])
        build = run_build(LAUNCHER, ISO_BYTES, self.PIN)
        self.assertEqual(build.returncode, 0, build.stderr)
        self.assertNotIn(PLACEHOLDER, build.answer)
        self.assertIn(f'root-password-hashed = "{FAKE_HASH}"', build.answer)
        self.assertEqual(
            set(build.answer.splitlines()) - set(ANSWER.splitlines()),
            {f'root-password-hashed = "{FAKE_HASH}"'},
        )

    def test_the_image_tag_follows_the_pin_the_answer_file_and_the_hook(self):
        tags = set()
        for pin, answer in (
            (self.PIN, ANSWER),
            ("0" * 64, ANSWER),
            (self.PIN, ANSWER + "\n"),
        ):
            with tempfile.TemporaryDirectory() as tmp:
                share = _share(Path(tmp), pin, answer)
                result = subprocess.run(
                    ["sh", str(LAUNCHER_PATH), "tag"],
                    capture_output=True,
                    text=True,
                    check=True,
                    env={
                        "PATH": os.environ["PATH"],
                        "PROXMOX_LAUNCHER_SHARE": str(share),
                    },
                )
                tags.add(result.stdout.strip())
        self.assertEqual(len(tags), 3)
        self.assertTrue(all(re.fullmatch(r"[0-9a-f]{16}", tag) for tag in tags))


if __name__ == "__main__":
    unittest.main()
