from __future__ import annotations

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

SCRIPT = PROJECT_ROOT / "roles/sys-svc-container/files/shell/install-cli.sh"
FIXTURES = Path(__file__).parent / "fixtures"
PATH_LITERALS = (
    "/etc/os-release",
    "/etc/yum.repos.d/",
    "/etc/apt/preferences.d",
    "/etc/apt/keyrings/docker.asc",
    "/etc/apt/sources.list.d/docker.list",
    "/var/lib/apt/lists/",
)
REAL_PROGRAMS = ("basename", "bash", "cat", "dirname", "mkdir", "mktemp", "mv")
STUBS = {
    "apt-get": "apt-get.sh",
    "dnf": "log_call.sh",
    "dpkg": "dpkg.sh",
    "pacman": "log_call.sh",
    "pacman-key": "log_call.sh",
    "rm": "rm.sh",
    "yum": "log_call.sh",
}
DEBIAN = 'ID=debian\nVERSION_CODENAME=trixie\nVERSION_ID="13"\n'
UBUNTU = 'ID=ubuntu\nID_LIKE=debian\nVERSION_CODENAME="noble"\n'
FEDORA = "ID=fedora\nVERSION_ID=43\n"
CENTOS = 'ID="centos"\nID_LIKE="rhel fedora"\nVERSION_ID="10"\n'
ARCH = "ID=arch\nBUILD_ID=rolling\n"
SANITIZE = "apt_repo.sh sanitize-sources debian 0"
ENSURE_KEY = "apt_repo.sh ensure-key-and-sanitize debian 1"
CLIENT = "docker-ce-cli"


class TestInstallCli(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.architecture = "amd64"
        source = read_text(str(SCRIPT))
        for literal in PATH_LITERALS:
            self.assertIn(literal, source)
            source = source.replace(literal, f"{self.root}{literal}")
        self.script = self.root / "shell" / "install-cli.sh"
        self.index = self.root / "var/lib/apt/lists"
        self.docker_list = self.root / "etc/apt/sources.list.d/docker.list"
        self.preferences = self.root / "etc/apt/preferences.d"
        self.repo_file = self.root / "etc/yum.repos.d/docker-ce.repo"
        self.bin_dir = self.root / "bin"
        self.trash = self.root / "trash"
        for directory in (
            self.bin_dir,
            self.trash,
            self.index,
            self.script.parent,
            self.docker_list.parent,
            self.repo_file.parent,
        ):
            directory.mkdir(parents=True)
        self.script.write_text(source)
        (self.script.parent / "apt_repo.sh").symlink_to(FIXTURES / "log_call.sh")
        for name in REAL_PROGRAMS:
            (self.bin_dir / name).symlink_to(shutil.which(name))
        for name, stub in STUBS.items():
            (self.bin_dir / name).symlink_to(FIXTURES / stub)

    def install(
        self,
        os_release: str,
        *args: str,
        failing: str,
    ) -> tuple[subprocess.CompletedProcess[str], list[str]]:
        """
        Args:
            os_release: content of /etc/os-release.
            args: arguments of the script.
            failing: regular expression of the calls that fail; empty for none.

        Returns:
            The finished process and the logged calls of this run.
        """
        (self.root / "etc/os-release").write_text(os_release)
        log = self.root / "calls.log"
        log.write_text("")
        done = subprocess.run(
            ["bash", str(self.script), *args],
            env={
                "PATH": str(self.bin_dir),
                "STUB_ARCHITECTURE": self.architecture,
                "STUB_FAILING": failing,
                "STUB_INDEX": str(self.index),
                "STUB_LOG": str(log),
                "STUB_ROOT": str(self.root),
                "STUB_TRASH": str(self.trash),
            },
            capture_output=True,
            text=True,
            check=False,
        )
        calls = log.read_text()  # nocheck: cache-read tempdir
        return done, calls.splitlines()

    def assert_installs(self, package: str, calls: list[str]) -> None:
        self.assertTrue(
            [call for call in calls if {"install", package} <= set(call.split())],
            f"nothing installs {package}: {calls}",
        )

    def assert_leaves_out(self, package: str, calls: list[str]) -> None:
        self.assertEqual([call for call in calls if package in call.split()], [])

    def test_debian_drops_an_old_docker_source_before_apt_reads_any_source(
        self,
    ) -> None:
        _, calls = self.install(DEBIAN, failing="")
        self.assertIn(SANITIZE, calls[: calls.index("apt-get update")])

    def test_debian_reads_the_docker_source_between_its_key_and_the_install(
        self,
    ) -> None:
        done, calls = self.install(DEBIAN, failing="")
        self.assertEqual(done.returncode, 0, done.stderr)
        installs = [i for i, call in enumerate(calls) if CLIENT in call.split()]
        self.assertEqual(
            len(installs), 1, "apt did not know docker's source at the first try"
        )
        self.assertEqual(
            calls[installs[0] - 2 : installs[0]], [ENSURE_KEY, "apt-get update"]
        )

    def test_without_the_docker_key_no_docker_source_is_left_behind(self) -> None:
        done, calls = self.install(DEBIAN, failing="ensure-key")
        self.assertNotEqual(done.returncode, 0, "a missing key passes as a success")
        self.assertFalse(self.docker_list.exists())
        self.assert_leaves_out(CLIENT, calls)

    def test_the_docker_source_names_the_host_architecture_and_its_release(
        self,
    ) -> None:
        key = self.root / "etc/apt/keyrings/docker.asc"
        for os_release, architecture, url, release in (
            (DEBIAN, "amd64", "https://download.docker.com/linux/debian", "trixie"),
            (UBUNTU, "arm64", "https://download.docker.com/linux/ubuntu", "noble"),
        ):
            with self.subTest(release=release):
                self.architecture = architecture
                self.install(os_release, failing="")
                source = self.docker_list.read_text()  # nocheck: cache-read tempdir
                self.assertEqual(
                    source,
                    f"deb [arch={architecture} signed-by={key}] {url} {release} stable\n",
                )

    def test_a_stale_package_index_is_replaced_and_the_install_tried_again(
        self,
    ) -> None:
        (self.index / "stale").touch()
        done, calls = self.install(DEBIAN, failing="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assert_installs(CLIENT, calls)

    def test_a_client_that_stays_missing_after_the_second_try_fails_the_run(
        self,
    ) -> None:
        done, _ = self.install(DEBIAN, failing=f"install.* {CLIENT}")
        self.assertNotEqual(done.returncode, 0, "a missing client passes as a success")

    def test_repo_only_prepares_the_repository_and_installs_no_client(self) -> None:
        for os_release in (DEBIAN, FEDORA, CENTOS):
            with self.subTest(os_release=os_release):
                self.docker_list.unlink(missing_ok=True)
                done, calls = self.install(os_release, "--repo-only", failing="")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assert_leaves_out(CLIENT, calls)
                self.assertTrue(
                    self.docker_list.exists()
                    or any("docker-ce.repo" in call for call in calls),
                    f"no docker repository was added: {calls}",
                )

    def test_repo_only_leaves_arch_alone_because_it_packages_docker_itself(
        self,
    ) -> None:
        done, calls = self.install(ARCH, "--repo-only", failing="")
        self.assertEqual((done.returncode, calls), (0, []))

    def test_ubuntu_blocks_its_own_compose_package_even_where_it_is_absent(
        self,
    ) -> None:
        done, calls = self.install(UBUNTU, failing="apt-get .*purge")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assert_installs(CLIENT, calls)
        (pin,) = self.preferences.iterdir()
        pinned = pin.read_text()  # nocheck: cache-read tempdir
        self.assertIn("docker-compose-v2", pinned)

    def test_debian_gets_no_pin_against_a_package_only_ubuntu_has(self) -> None:
        self.install(DEBIAN, failing="")
        self.assertFalse(self.preferences.exists(), "debian got the pin of ubuntu")

    def test_fedora_adds_the_repository_with_either_generation_of_dnf(self) -> None:
        for refused in ("--add-repo", "addrepo"):
            with self.subTest(refused=refused):
                done, calls = self.install(FEDORA, failing=refused)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assert_installs(CLIENT, calls)

    def test_fedora_installs_nothing_when_the_repository_cannot_be_added(self) -> None:
        done, calls = self.install(FEDORA, failing="config-manager")
        self.assertNotEqual(done.returncode, 0, "a missing source passes as a success")
        self.assert_leaves_out(CLIENT, calls)

    def test_a_repository_file_with_content_is_not_added_a_second_time(self) -> None:
        for content, added in (("[docker-ce-stable]\n", False), ("", True)):
            with self.subTest(content=content):
                self.repo_file.write_text(content)
                _, calls = self.install(FEDORA, failing="")
                self.assertEqual(
                    any("config-manager" in call for call in calls), added, calls
                )

    def test_centos_without_dnf_installs_with_yum(self) -> None:
        (self.bin_dir / "dnf").unlink()
        done, calls = self.install(CENTOS, failing="")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assert_installs(CLIENT, calls)

    def test_centos_without_the_plugins_still_gets_a_client(self) -> None:
        for missing, client in (
            ("docker-buildx-plugin", CLIENT),
            (CLIENT, "docker"),
        ):
            with self.subTest(missing=missing):
                done, calls = self.install(CENTOS, failing=f"install.* {missing}")
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(calls[-1].split()[-1], client)

    def test_a_derivative_uses_the_package_manager_of_its_parent(self) -> None:
        for os_release, program in (
            ("ID=manjaro\nID_LIKE=arch\n", "pacman"),
            ("ID=raspbian\nID_LIKE=debian\nVERSION_CODENAME=trixie\n", "apt-get"),
            ('ID="rocky"\nID_LIKE="rhel centos fedora"\n', "dnf"),
        ):
            with self.subTest(os_release=os_release):
                done, calls = self.install(os_release, failing="")
                self.assertEqual(done.returncode, 0, done.stderr)
                used, *_, package = calls[-1].split()
                self.assertEqual(used, program)
                self.assertTrue(package.startswith("docker"), calls)

    def test_an_unsupported_distribution_is_refused_by_its_name(self) -> None:
        done, calls = self.install("ID=alpine\nVERSION_ID=3.23.0\n", failing="")
        self.assertNotEqual(done.returncode, 0, "no client passes as a success")
        self.assertIn("alpine", done.stderr)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
