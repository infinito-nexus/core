from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

PKGBUILD = PROJECT_ROOT / "packaging" / "arch" / "PKGBUILD"
ROLE_PACKAGES = PROJECT_ROOT / "roles" / "sys-svc-container" / "meta" / "packages.yml"
SOURCE_DEPENDS = Path(__file__).parent / "fixtures" / "pkgbuild_depends.sh"
ROLE_IDS = ("container-runtime", "docker-cli")
ROLE_SET = {
    "container-runtime": {"Archlinux": ["docker"]},
    "docker-cli": {"Archlinux": ["docker-buildx", "docker-compose"]},
}


def pkgbuild_depends(path: Path) -> list[str]:
    """Args:
        path: a PKGBUILD.

    Returns:
        Its ``depends`` array as makepkg reads it, by sourcing the file in bash.
    """
    result = subprocess.run(
        ["bash", str(SOURCE_DEPENDS), str(path)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return result.stdout.splitlines()


def missing_docker_cli_packages(path: Path, packages: dict) -> list[str]:
    """Args:
        path: a PKGBUILD.
        packages: a parsed ``meta/packages.yml`` of sys-svc-container.

    Returns:
        Every Archlinux ``container-runtime`` and ``docker-cli`` package the
        PKGBUILD does not depend on.
    """
    depends = set(pkgbuild_depends(path))
    return [
        name
        for package_id in ROLE_IDS
        for name in packages[package_id]["Archlinux"]
        if name not in depends
    ]


def _pkgbuild(folder: str, depends: str) -> Path:
    """Args:
        folder: a scratch directory.
        depends: the words of the ``depends`` array.

    Returns:
        A PKGBUILD in the folder declaring those depends.
    """
    path = Path(folder) / "PKGBUILD"
    path.write_text(f"pkgname=probe\ndepends=({depends})\npackage() {{ :; }}\n")
    return path


class TestArchDockerCliPackages(unittest.TestCase):
    def test_pkgbuild_depends_on_the_role_docker_cli_set(self):
        packages = load_yaml_any(str(ROLE_PACKAGES))
        self.assertEqual(missing_docker_cli_packages(PKGBUILD, packages), [])

    def test_positive_control_the_full_set_passes(self):
        with tempfile.TemporaryDirectory() as folder:
            path = _pkgbuild(folder, "'docker'\n  'docker-buildx'\n  'docker-compose'")
            self.assertEqual(missing_docker_cli_packages(path, ROLE_SET), [])

    def test_negative_control_a_pkgbuild_without_buildx_is_flagged(self):
        with tempfile.TemporaryDirectory() as folder:
            path = _pkgbuild(folder, "'docker'\n  'docker-compose'")
            self.assertEqual(
                missing_docker_cli_packages(path, ROLE_SET), ["docker-buildx"]
            )

    def test_negative_control_a_commented_dependency_is_flagged(self):
        with tempfile.TemporaryDirectory() as folder:
            path = _pkgbuild(
                folder, "'docker'\n  # 'docker-buildx'\n  'docker-compose'"
            )
            self.assertEqual(
                missing_docker_cli_packages(path, ROLE_SET), ["docker-buildx"]
            )


if __name__ == "__main__":
    unittest.main()
