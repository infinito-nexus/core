from __future__ import annotations

import os
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

BUILD = PROJECT_ROOT / "roles/web-app-semaphore/files/shell/runner/build.sh"
SHIPPED = PROJECT_ROOT / "roles/web-app-semaphore/files"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
PINNED = FIXTURES / "job_pool-v2.20.24.go.txt"
SYSTEM_FOLDERS = (
    "/etc/ssh/ssh_config.d",
    "/root/.ansible/collections",
    "/usr/share/ansible/collections",
)
TARGET = "services/runners/job_pool.go"
TOP = "semaphore-2.20.24"
FIELD = re.compile(r"^\s*(\w+):\s*(.+?),\s*$")


def _tarball(root: Path, source: str) -> Path:
    member = root / TOP / TARGET
    member.parent.mkdir(parents=True)
    member.write_text(source, encoding="utf-8")
    tarball = root / "src.tar.gz"
    with tarfile.open(tarball, "w:gz") as archive:
        archive.add(root / TOP, arcname=TOP)
    return tarball


def _build(tarball: Path, dest: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["bash", str(BUILD), "semaphore", str(tarball), str(dest)],
        env={**os.environ, "INFINITO_SRC_DIR": str(PROJECT_ROOT)},
        capture_output=True,
        text=True,
        check=False,
    )


def _transport(source: str) -> dict[str, str]:
    """Args:
        source: Go source holding newHTTPClient.

    Returns:
        The fields of its http.Transport literal, name to value.
    """
    lines = source.splitlines()
    start = next(i for i, line in enumerate(lines) if "&http.Transport{" in line)
    fields = {}
    for line in lines[start + 1 :]:
        if line.strip() == "},":
            break
        match = FIELD.match(line)
        if match:
            fields[match.group(1)] = match.group(2)
    return fields


class TestRunnerSourcePatch(unittest.TestCase):
    def setUp(self) -> None:
        self.pinned = read_text(str(PINNED))

    def test_the_built_runner_client_reads_the_proxy_environment(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            result = _build(_tarball(root, self.pinned), root / "src")
            self.assertEqual(result.returncode, 0, result.stderr)
            built = root / "src" / TARGET
            patched = built.read_text(encoding="utf-8")  # nocheck: cache-read - tempdir
        transport = _transport(patched)
        self.assertEqual(transport.get("Proxy"), "http.ProxyFromEnvironment")
        self.assertEqual(
            {k: v for k, v in transport.items() if k != "Proxy"},
            _transport(self.pinned),
        )

    def test_a_source_the_patch_no_longer_fits_fails_the_build_step(self) -> None:
        released = self.pinned.replace(
            "\t\tTransport: &http.Transport{\n",
            "\t\tTransport: &http.Transport{\n\t\t\tProxy:                 http.ProxyFromEnvironment,\n",
        )
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            result = _build(_tarball(root, released), root / "src")
        self.assertNotEqual(result.returncode, 0)


class TestRunnerAccount(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in ("groupadd", "useradd"):
            (self.bin / name).symlink_to(FIXTURES / "accounts.sh")
        files = self.root / "files"
        (files / "shell" / "runner").mkdir(parents=True)
        for shipped in ("python", "shell/repository"):
            (files / shipped).symlink_to(SHIPPED / shipped)
        source = read_text(str(BUILD))
        for literal in SYSTEM_FOLDERS:
            self.assertIn(literal, source)
            source = source.replace(literal, f"{self.root}{literal}")
        self.script = files / "shell" / "runner" / "build.sh"
        self.script.write_text(source, encoding="utf-8")
        self.collection = self.root / "root/.ansible/collections/ansible_collections"
        self.collection.mkdir(parents=True)

    def account(self) -> subprocess.CompletedProcess:
        return subprocess.run(
            [
                "bash",
                str(self.script),
                "account",
                "runner",
                str(os.getuid()),
                str(os.getgid()),
                str(self.root / "app-control"),
                str(self.root / "work"),
            ],
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "INFINITO_SRC_DIR": str(self.root),
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_runner_account_can_read_the_collections_root_installed(self) -> None:
        module = self.collection / "community" / "module.py"
        module.parent.mkdir(mode=0o700)
        module.touch(mode=0o600)
        done = self.account()
        self.assertEqual(done.returncode, 0, done.stderr)
        shared = self.root / "usr/share/ansible/collections/ansible_collections"
        for path, access in (("community", 0o005), ("community/module.py", 0o004)):
            mode = (shared / path).stat().st_mode
            self.assertEqual(mode & 0o007, access, f"{path} is {stat.filemode(mode)}")

    def test_a_base_image_without_collections_fails_the_step(self) -> None:
        self.collection.rmdir()
        done = self.account()
        self.assertNotEqual(done.returncode, 0, "the step shared no collections")

    def test_the_work_directory_is_closed_to_every_other_account(self) -> None:
        done = self.account()
        self.assertEqual(done.returncode, 0, done.stderr)
        mode = (self.root / "work").stat().st_mode
        self.assertEqual(mode & 0o077, 0, f"the directory is {stat.filemode(mode)}")

    @unittest.skipUnless(shutil.which("ssh"), "ssh is not installed")
    def test_ssh_takes_the_egress_proxy_only_while_the_task_names_one(self) -> None:
        done = self.account()
        self.assertEqual(done.returncode, 0, done.stderr)
        (config,) = (self.root / "etc/ssh/ssh_config.d").iterdir()
        for case, proxy, routed in (
            ("an isolated runner", {"EGRESS_PROXY": "egress:3128"}, 1),
            ("a runner without a proxy", {}, 0),
        ):
            with self.subTest(case):
                read = subprocess.run(
                    ["ssh", "-G", "-F", str(config), "one.example"],
                    env={"PATH": os.environ["PATH"], **proxy},
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(read.returncode, 0, read.stderr)
                commands = [
                    line.split()
                    for line in read.stdout.splitlines()
                    if line.startswith("proxycommand ")
                ]
                self.assertEqual(len(commands), routed, commands)
                for command in commands:
                    self.assertTrue(Path(command[2]).is_file(), command)
                    self.assertEqual(command[3:], ["%h", "%p"])


class TestCustomRoles(unittest.TestCase):
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src = root / "src"
        self.staging = self.src / "build" / "custom-roles"
        self.staging.mkdir(parents=True)
        self.venv = root / "venv"
        (self.venv / "bin").mkdir(parents=True)
        (self.venv / "bin" / "infinito").symlink_to(FIXTURES / "infinito.sh")

    def closed_role(self, name: str) -> Path:
        """Args:
            name: the folder below ``roles/``.

        Returns:
            Its task file, which only the owner may read.
        """
        role = self.src / "roles" / name
        role.mkdir(parents=True)
        role.chmod(0o700)
        task = role / "main.yml"
        task.touch(mode=0o600)
        return task

    def roles(self, failing: str, listed: str) -> subprocess.CompletedProcess:
        """Args:
            failing: the ``administration roles`` subcommand that fails.
            listed: what ``administration roles list --paths`` prints.

        Returns:
            The finished ``roles`` step.
        """
        return subprocess.run(
            ["bash", str(BUILD), "roles"],
            env={
                "PATH": os.environ["PATH"],
                "INFINITO_SRC_DIR": str(self.src),
                "INFINITO_VENV_DIR": str(self.venv),
                "ROLES_FAILING": failing,
                "ROLES_LISTED": listed,
            },
            capture_output=True,
            text=True,
            check=False,
        )

    def test_the_pulled_roles_turn_readable_and_their_staging_folder_goes(self) -> None:
        pulled = [self.closed_role("web-app-one"), self.closed_role("web app two")]
        shipped = self.closed_role("web-app-shipped")
        done = self.roles("none", "roles/web-app-one\nroles/web app two\n")
        self.assertEqual(done.returncode, 0, done.stderr)
        for task in pulled:
            self.assertEqual(task.stat().st_mode & 0o777, 0o644, task)
            self.assertEqual(task.parent.stat().st_mode & 0o777, 0o755, task)
        self.assertEqual(shipped.stat().st_mode & 0o777, 0o600)
        self.assertFalse(self.staging.exists())

    def test_a_checkout_without_custom_roles_builds(self) -> None:
        done = self.roles("none", "")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_failed_pull_or_listing_fails_the_step(self) -> None:
        for failing in ("pull", "list"):
            with self.subTest(failing):
                done = self.roles(failing, "")
                self.assertNotEqual(done.returncode, 0, f"the failed {failing} passed")


if __name__ == "__main__":
    unittest.main()
