from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import dataclass
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

PACKAGE = "scripts/install/package.sh"
STAGE = "scripts/install/stage.sh"
TOOL_STUB = Path(__file__).parent / "fixtures" / "package_tool.sh"
DOCKER_CLI = "docker-cli.sh"
HOST_TOOLS = (
    "basename",
    "bash",
    "cp",
    "dirname",
    "find",
    "grep",
    "head",
    "mkdir",
    "rm",
    "tar",
    "touch",
)


@dataclass(frozen=True)
class Family:
    """
    Args:
        manager: package manager that identifies the family.
        builder: tool that builds the package.
        tools: every other tool that needs a stand-in.
        result: package the builder writes, relative to the work folder.
        install: call that installs one local package file.
    """

    manager: str
    builder: str
    tools: tuple[str, ...]
    result: str
    install: str


FAMILIES = (
    Family(
        "pacman",
        "su",
        ("chown",),
        "infinito-nexus-arch-build/packaging/arch/infinito-nexus-18.0.0-1-any.pkg.tar.zst",
        "pacman -U --noconfirm",
    ),
    Family(
        "apt-get",
        "dpkg-buildpackage",
        ("dpkg",),
        "infinito-nexus_18.0.0-1_all.deb",
        "dpkg -i",
    ),
    Family(
        "dnf",
        "rpmbuild",
        ("rpm",),
        "infinito-nexus-fedora-build/rpmbuild/RPMS/noarch/infinito-nexus-18.0.0-1.noarch.rpm",
        "rpm -U",
    ),
)
APT = FAMILIES[1]
DNF = FAMILIES[2]


class TestPackageRefresh(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def _run(
        self, family: Family, *arguments: str, exported: bool = False
    ) -> tuple[subprocess.CompletedProcess, list[str]]:
        """
        Args:
            family: distribution family whose tools are on PATH.
            arguments: arguments of package.sh.
            exported: the caller names the work folder, default.env another one.

        Returns:
            The finished process and every call of a stand-in in order.
        """
        case = Path(tempfile.mkdtemp(dir=self.root))
        repo = case / "repo"
        for rel in (PACKAGE, STAGE):
            target = repo / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(PROJECT_ROOT / rel, target)
        shutil.copytree(PROJECT_ROOT / "packaging", repo / "packaging")
        self.work = case / "work"
        self.work.mkdir()
        (self.work / "infinito-nexus_0.0.0-1_all.deb").touch()
        configured = case / "configured" if exported else self.work
        caller = {"INFINITO_PACKAGE_WORK_DIR": str(self.work)} if exported else {}
        (repo / "default.env").write_text(
            f"INFINITO_DOCKER_CLI_INSTALL_SCRIPT={DOCKER_CLI}\n"
            f"INFINITO_PACKAGE_WORK_DIR={configured}\n"
        )
        shutil.copy2(TOOL_STUB, repo / DOCKER_CLI)
        bin_dir = case / "bin"
        bin_dir.mkdir()
        for tool in HOST_TOOLS:
            (bin_dir / tool).symlink_to(
                shutil.which(tool, path=os.defpath) or shutil.which(tool)
            )
        for tool in (family.manager, family.builder, *family.tools):
            (bin_dir / tool).symlink_to(TOOL_STUB)
        log = case / "calls.log"
        log.touch()
        done = subprocess.run(
            [str(bin_dir / "bash"), str(repo / PACKAGE), *arguments],
            env={
                "PATH": str(bin_dir),
                "PACKAGE_LOG": str(log),
                "PACKAGE_BUILDER": family.builder,
                "PACKAGE_RESULT": str(self.work / family.result),
                **caller,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        return done, log.read_text().splitlines()  # nocheck: cache-read  stub call log

    def test_refresh_only_builds_the_package_and_installs_that_build(self) -> None:
        for family in FAMILIES:
            with self.subTest(manager=family.manager):
                done, calls = self._run(family, "refresh")
                self.assertEqual(done.returncode, 0, done.stderr)
                rest = [call for call in calls if not call.startswith("chown ")]
                self.assertEqual(len(rest), 2, rest)
                self.assertTrue(rest[0].startswith(f"{family.builder} "), rest)
                self.assertEqual(
                    rest[1], f"{family.install} {self.work / family.result}"
                )

    def test_refresh_leaves_no_package_of_an_earlier_version(self) -> None:
        done, _ = self._run(APT, "refresh")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            [path.name for path in self.work.glob("*.deb")], [Path(APT.result).name]
        )

    def test_the_work_folder_of_the_caller_wins_over_default_env(self) -> None:
        done, calls = self._run(DNF, "refresh", exported=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(calls[-1], f"{DNF.install} {self.work / DNF.result}")

    def test_a_run_without_the_argument_loads_the_dependencies(self) -> None:
        done, calls = self._run(DNF)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("dnf -y install rpm-build rsync", calls)
        self.assertIn(f"dnf -y install {self.work / DNF.result}", calls)

    def test_an_unknown_argument_installs_nothing(self) -> None:
        done, calls = self._run(DNF, "refersh")
        self.assertEqual((done.returncode, calls), (2, []))
        self.assertIn("usage", done.stderr)


if __name__ == "__main__":
    unittest.main()
