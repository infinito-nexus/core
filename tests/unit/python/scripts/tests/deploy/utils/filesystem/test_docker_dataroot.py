from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from itertools import pairwise
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "utils"
    / "filesystem"
    / "docker_dataroot.sh"
)
STUB = (
    "#!/usr/bin/env bash\n"
    'name="$(basename "$0")"\n'
    'printf "%s %s\\n" "${name}" "$*" >>"${STUB_LOG}"\n'
    'case "${name}" in\n'
    "  id) echo 0 ;;\n"
    "  awk) echo 10 ;;\n"
    "  losetup) echo /dev/infinito-test-loop ;;\n"
    '  mount) touch "${STUB_LOG}.mounted" ;;\n'
    '  mountpoint) [ "$2" = /mnt/docker-fs ] && [ -e "${STUB_LOG}.mounted" ] ;;\n'
    '  zpool) [ "$1" != list ] ;;\n'
    '  systemctl) [ "$1" != cat ] ;;\n'
    "  tee) cat >/dev/null ;;\n"
    "esac\n"
)
STUBBED = (
    "id",
    "awk",
    "losetup",
    "mountpoint",
    "zpool",
    "zfs",
    "mkfs.ext4",
    "mkfs.btrfs",
    "btrfs",
    "mount",
    "systemctl",
    "python3",
    "modprobe",
    "mknod",
    "mkdir",
    "rm",
    "truncate",
    "install",
    "tee",
)


def apply(fstype: str) -> tuple[subprocess.CompletedProcess, list[list[str]]]:
    """
    Args:
        fstype: the filesystem the script is asked to put the data root on.

    Returns:
        The finished process and the argv of every stubbed call, tool first.
    """
    done, calls, _ = run(fstype, True)
    return done, calls


def run(
    fstype: str, with_helper: bool
) -> tuple[subprocess.CompletedProcess, list[list[str]], str]:
    """
    Args:
        fstype: the filesystem the script is asked to put the data root on.
        with_helper: whether the data-root helper exists at the stated path.

    Returns:
        The finished process, the argv of every stubbed call, tool first, and
        the helper path passed to the script.
    """
    with tempfile.TemporaryDirectory() as tmp:
        helper = Path(tmp) / "set_data_root.py"
        if with_helper:
            helper.touch()
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        for name in STUBBED:
            stub = bin_dir / name
            stub.write_text(STUB)
            stub.chmod(0o755)
        log = Path(tmp) / "calls.log"
        log.touch()
        env = {
            k: v
            for k, v in os.environ.items()
            if k not in ("BASH_ENV", "GITHUB_STEP_SUMMARY")
        }
        env.update(PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}", STUB_LOG=str(log))
        done = subprocess.run(
            ["bash", str(SCRIPT), fstype, "true", "30G", "unit-node", str(helper)],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        calls = [line.split() for line in read_text(str(log)).splitlines()]
        return done, calls, str(helper)


class TestDockerDatarootHelper(unittest.TestCase):
    def test_the_stated_helper_writes_the_data_root(self) -> None:
        done, calls, helper = run("ext4", True)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn(
            ["python3", helper, "/etc/docker/daemon.json", "/mnt/docker-fs/docker"],
            calls,
        )

    def test_a_missing_helper_stops_before_any_change(self) -> None:
        done, calls, helper = run("ext4", False)
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn(helper, done.stderr)
        changing = {"losetup", "truncate", "mkfs.ext4", "mount", "systemctl", "python3"}
        self.assertEqual([argv for argv in calls if argv[0] in changing], [])


class TestDockerDatarootZfs(unittest.TestCase):
    def test_the_stubbed_zfs_path_applies(self) -> None:
        done, _ = apply("zfs")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("status=applied-pending-docker", done.stdout)

    def test_the_pool_returns_freed_blocks_to_the_sparse_image(self) -> None:
        _, calls = apply("zfs")
        creates = [argv for argv in calls if argv[:2] == ["zpool", "create"]]
        self.assertEqual(len(creates), 1, calls)
        self.assertIn(("-o", "autotrim=on"), list(pairwise(creates[0])))

    def test_the_throwaway_pool_skips_sync_writes_and_access_times(self) -> None:
        _, calls = apply("zfs")
        creates = [argv for argv in calls if argv[:2] == ["zpool", "create"]]
        self.assertEqual(len(creates), 1, calls)
        pairs = list(pairwise(creates[0]))
        for option in (
            ("-o", "ashift=12"),
            ("-O", "atime=off"),
            ("-O", "sync=disabled"),
            ("-O", "dnodesize=auto"),
        ):
            with self.subTest(option=option):
                self.assertIn(option, pairs)


DISCARD = {"ext4": "discard,noatime", "btrfs": "discard=async,noatime"}


class TestDockerDatarootLoopMount(unittest.TestCase):
    def test_the_stubbed_mount_paths_apply(self) -> None:
        for fstype in DISCARD:
            with self.subTest(fstype=fstype):
                done, _ = apply(fstype)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                self.assertIn("status=applied-pending-docker", done.stdout)

    def test_the_mount_returns_freed_blocks_to_the_sparse_image(self) -> None:
        for fstype, option in DISCARD.items():
            with self.subTest(fstype=fstype):
                _, calls = apply(fstype)
                mounts = [argv for argv in calls if argv[0] == "mount"]
                self.assertEqual(len(mounts), 1, calls)
                self.assertIn(("-t", fstype), list(pairwise(mounts[0])))
                self.assertIn(("-o", option), list(pairwise(mounts[0])))


class TestDockerDatarootLoopAttach(unittest.TestCase):
    def test_the_loop_bypasses_the_page_cache_of_its_backing_image(self) -> None:
        for fstype in (*DISCARD, "zfs"):
            with self.subTest(fstype=fstype):
                _, calls = apply(fstype)
                attaches = [
                    argv for argv in calls if argv[0] == "losetup" and "--show" in argv
                ]
                self.assertEqual(len(attaches), 1, calls)
                self.assertIn("--direct-io=on", attaches[0])


if __name__ == "__main__":
    unittest.main()
