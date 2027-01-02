# covers: roles/web-app-flowise/files/Dockerfile
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT
from utils.cache.files import read_text

DOCKERFILE = PROJECT_ROOT / "roles/web-app-flowise/files/Dockerfile"
NPM = Path(__file__).parent / "fixtures" / "_npm.py"
INSTALL = "npm install"
VERSIONS = {"FLOWISE_VERSION": "3.1.4", "FLOWISE_SQLITE_VERSION": "12.4.1"}


def _npm_steps(dockerfile: str) -> str:
    """
    Args:
        dockerfile: text of the Dockerfile.

    Returns:
        The shell steps of the RUN instruction that installs Flowise, up to
        the installation.
    """
    (run,) = [
        line.removeprefix("RUN ")
        for line in dockerfile.replace("\\\n", " ").splitlines()
        if line.startswith("RUN ") and INSTALL in line
    ]
    steps = [step.strip() for step in run.split("&&")]
    (install,) = [index for index, step in enumerate(steps) if INSTALL in step]
    return " && ".join(steps[: install + 1])


class TestWrapperPackage(unittest.TestCase):
    def _installed(self, steps: str) -> tuple[dict, list[dict]]:
        """
        Args:
            steps: the shell steps to run in a home named like the image's.

        Returns:
            ``(wrapper manifest, manifests of the installed packages)``.
        """
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp) / "flowise"
            home.mkdir()
            tools = Path(tmp) / "bin"
            tools.mkdir()
            shutil.copy(NPM, tools / "npm")
            (tools / "npm").chmod(0o755)
            shim = steps.replace("/tmp/", f"{tmp}/")
            subprocess.run(
                ["sh", "-c", shim],
                cwd=home,
                check=True,
                env={
                    **VERSIONS,
                    "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
                },
            )
            wrapper = json.loads(read_text(str(home / "package.json")))
            packages = [
                json.loads(read_text(str(path)))
                for path in sorted(home.glob("node_modules/*/package.json"))
            ]
        return wrapper, packages

    def test_only_the_installed_package_bears_the_name_of_flowise(self) -> None:
        wrapper, packages = self._installed(_npm_steps(read_text(str(DOCKERFILE))))
        self.assertEqual(packages, [{"name": "flowise", "version": "3.1.4"}])
        self.assertNotIn(wrapper["name"], {package["name"] for package in packages})

    def test_the_wrapper_still_pins_the_database_driver(self) -> None:
        wrapper, _packages = self._installed(_npm_steps(read_text(str(DOCKERFILE))))
        self.assertEqual(wrapper["overrides"], {"better-sqlite3": "^12.4.1"})

    def test_negative_control_npm_names_the_wrapper_after_its_folder(self) -> None:
        wrapper, packages = self._installed(
            f'npm init -y && {INSTALL} --omit=dev "flowise@3.1.4"'
        )
        self.assertEqual(wrapper["name"], packages[0]["name"])


if __name__ == "__main__":
    unittest.main()
