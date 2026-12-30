# covers: roles/web-app-shopware/files/shell/init.sh roles/web-app-shopware/meta/services.yml roles/web-app-shopware/meta/volumes.yml roles/web-app-shopware/tests/integration/python/fixtures/php.sh
from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.kubernetes.rights import declared_rights
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_META_VOLUMES

NAME = "web-app-shopware"
ROLE = PROJECT_ROOT / "roles" / NAME
INIT = ROLE / "files/shell/init.sh"
PHP = Path(__file__).parent / "fixtures" / "php.sh"
SERVICE = "init"
APP = "/var/www/html"
MARKER = f"{APP}/.infinito"


def _writable() -> tuple[str, ...]:
    """
    Returns:
        The folders ``rights`` open for the init service.
    """
    services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
    return declared_rights(NAME, services)[SERVICE].writable


def _open_folders() -> set[str]:
    """
    Returns:
        The folders the pod of the init service may write to: its volumes, and
        what its ``rights`` name.
    """
    return {
        *_writable(),
        *(
            mount["target"]
            for volume in load_yaml(str(ROLE / ROLE_FILE_META_VOLUMES)).values()
            if volume["type"] == "volume"
            for mount in volume.get("mounts", ())
            if mount["service"] == SERVICE
        ),
    }


class TestInitRights(unittest.TestCase):
    def _install(self, folders: set[str]) -> tuple[subprocess.CompletedProcess, Path]:
        """
        Args:
            folders: the folders the script may write to; the rest of the image
                is read-only.

        Returns:
            The finished script, and the root it ran in.
        """
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root, tools = Path(scratch.name, "image"), Path(scratch.name, "tools")
        for folder in (APP, *_open_folders()):
            (root / folder.strip("/")).mkdir(parents=True, exist_ok=True)
        tools.mkdir()
        (tools / "php").symlink_to(PHP)
        script = tools / "init.sh"
        script.write_text(read_text(str(INIT)).replace(APP, f"{root}{APP}"))
        found = root.rglob("*")  # nocheck: project-walk  the fixture tempdir
        closed = [
            path
            for path in (root, *found)
            if path.is_dir()
            and not any(
                path.is_relative_to(root / folder.strip("/")) for folder in folders
            )
        ]
        for path in closed:
            path.chmod(0o555)
            self.addCleanup(path.chmod, 0o755)
        done = subprocess.run(
            ["/bin/sh", str(script)],
            env={
                **os.environ,
                "PATH": f"{tools}:{os.environ['PATH']}",
                "STUB_LOG": str(tools),
                "STUB_IMAGE": str(root),
                "STUB_LOCK": "fixture",
                "STUB_DB_TABLES": "0",
                "INIT_PHP_MEMORY_LIMIT": "512M",
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        return done, root

    @unprivileged
    def test_a_first_install_ends_with_its_marker(self) -> None:
        done, root = self._install(_open_folders())
        self.assertEqual(0, done.returncode, done.stdout + done.stderr)
        self.assertTrue((root / MARKER.strip("/") / "installed").is_file())

    @unprivileged
    def test_a_pod_without_one_of_its_writable_folders_does_not_finish(self) -> None:
        for folder in _writable():
            with self.subTest(folder=folder):
                done, _ = self._install(_open_folders() - {folder})
                self.assertNotEqual(0, done.returncode)
                self.assertNotIn("Initialization complete", done.stdout)


if __name__ == "__main__":
    unittest.main()
