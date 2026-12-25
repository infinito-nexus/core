from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-svc-cdn/files/shell/build_assets.sh"
FIXTURES = Path(__file__).parent / "fixtures"
MANIFESTS = ["package-lock.json", "package.json"]


def _files(folder: Path) -> list[str]:
    return sorted(
        path.relative_to(folder).as_posix()
        for path in folder.rglob("*")  # nocheck: project-walk tempdir
        if path.is_file()
    )


class TestBuildAssets(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        bin_dir = self.root / "bin"
        self.web = self.root / "web root"
        self.roles = self.root / "roles"
        self.packages = self.root / "packages"
        self.scratch = self.root / "scratch"
        for folder in (bin_dir, self.web, self.roles, self.packages, self.scratch):
            folder.mkdir()
        for name in ("npm", "node"):
            (bin_dir / name).symlink_to(FIXTURES / f"{name}.sh")
        self.env = {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(self.scratch),
            "CDN_WEB_ROOT": str(self.web),
            "ROLES_DIR": str(self.roles),
            "STUB_PACKAGES": str(self.packages),
            "STUB_FAIL": "",
        }

    def declare(self, role: str, packages: dict[str, str]) -> Path:
        """
        Args:
            role: the role whose staged manifests ask for the packages.
            packages: the version npm installs per package name.

        Returns:
            The folder npm installs the packages of the role into.
        """
        (self.roles / role).mkdir()
        for manifest in MANIFESTS:
            (self.roles / role / manifest).write_text("{}")
        modules = self.packages / role / "node_modules"
        modules.mkdir(parents=True)
        for name, version in packages.items():
            dist = modules / name / "dist"
            dist.mkdir(parents=True)
            (dist / "bundle.js").write_text(version)
            (modules / name / "package.json").write_text(
                json.dumps({"name": name, "version": version})
            )
        return modules

    def mirror(self) -> int:
        return subprocess.run(
            ["sh", str(SCRIPT)], env=self.env, capture_output=True, check=False
        ).returncode

    def served(self) -> list[str]:
        """
        Returns:
            The path of every bundle below the CDN's ``npm`` folder.
        """
        return [path for path in _files(self.web / "npm") if path.endswith("bundle.js")]

    def test_the_packages_of_every_role_are_served_by_name_and_version(self) -> None:
        self.declare("web-app-a", {"bootstrap": "5.3.3", "@scope/icons": "1.11.3"})
        self.declare("web-app-b", {"bootstrap": "4.6.2"})
        self.assertEqual(self.mirror(), 0)
        self.assertEqual(
            self.served(),
            [
                "@scope/icons@1.11.3/dist/bundle.js",
                "bootstrap@4.6.2/dist/bundle.js",
                "bootstrap@5.3.3/dist/bundle.js",
            ],
        )

    def test_a_folder_marker_inside_a_package_is_no_package_of_its_own(self) -> None:
        modules = self.declare("web-app-a", {"bootstrap": "5.3.3"})
        (modules / "bootstrap" / "dist" / "package.json").write_text(
            json.dumps({"type": "module"})
        )
        self.assertEqual(self.mirror(), 0)
        self.assertEqual(
            [path.name for path in (self.web / "npm").iterdir()], ["bootstrap@5.3.3"]
        )

    def test_a_deploy_without_frontend_dependencies_passes(self) -> None:
        (self.roles / "web-app-a").mkdir()
        self.assertEqual(self.mirror(), 0)
        self.assertEqual(self.served(), [])

    def test_an_update_keeps_the_versions_that_cached_pages_still_name(self) -> None:
        old = self.web / "npm" / "bootstrap@5.3.2" / "dist" / "bundle.js"
        old.parent.mkdir(parents=True)
        old.write_text("5.3.2")
        self.declare("web-app-a", {"bootstrap": "5.3.3"})
        self.assertEqual(self.mirror(), 0)
        self.assertEqual(
            self.served(),
            ["bootstrap@5.3.2/dist/bundle.js", "bootstrap@5.3.3/dist/bundle.js"],
        )

    def test_the_read_only_manifests_are_installed_elsewhere_and_cleaned_up(
        self,
    ) -> None:
        self.declare("web-app-a", {"bootstrap": "5.3.3"})
        self.assertEqual(self.mirror(), 0)
        self.assertEqual(_files(self.roles / "web-app-a"), MANIFESTS)
        self.assertEqual(list(self.scratch.iterdir()), [])

    def test_a_failed_install_fails_the_build(self) -> None:
        self.declare("web-app-a", {"bootstrap": "5.3.3"})
        self.declare("web-app-b", {"bootstrap": "4.6.2"})
        self.env["STUB_FAIL"] = "web-app-a"
        self.assertNotEqual(self.mirror(), 0)
        self.assertEqual(list(self.scratch.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
