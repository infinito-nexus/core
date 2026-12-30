# covers: roles/web-app-opencloud/vars/main.yml roles/web-app-opencloud/meta/services.yml roles/web-app-opencloud/meta/volumes.yml roles/web-app-opencloud/tests/integration/python/fixtures/opencloud.sh
from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, StrictUndefined, select_autoescape

from tests.utils.unprivileged import unprivileged
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml, load_yaml_any
from utils.kubernetes.rights import declared_rights
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)

NAME = "web-app-opencloud"
ROLE = PROJECT_ROOT / "roles" / NAME
SERVICE = "opencloud"
OPENCLOUD = Path(__file__).parent / "fixtures" / "opencloud.sh"


def _volumes() -> dict[str, str]:
    """
    Returns:
        The folder of each volume the pod mounts, by the name of the volume.
    """
    return {
        name: mount["target"]
        for name, volume in load_yaml(str(ROLE / ROLE_FILE_META_VOLUMES)).items()
        if volume["type"] == "volume"
        for mount in volume.get("mounts", ())
        if mount["service"] == SERVICE
    }


def _open_folders() -> set[str]:
    """
    Returns:
        The folders the pod may write to: its volumes, and what its ``rights``
        name.
    """
    services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
    writable = declared_rights(NAME, services)[SERVICE].writable
    return {*_volumes().values(), *writable}


def _command(root: Path) -> str:
    """
    Args:
        root: the folder that stands for the root of the image.

    Returns:
        The start command of the role, as the shell of the container gets it.
    """
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["quote"] = shlex.quote
    env.filters["path_join"] = lambda parts: str(Path(*parts))
    declared = load_yaml(str(ROLE / ROLE_FILE_VARS_MAIN))
    proxy_config = env.from_string(declared["OPENCLOUD_PROXY_CONFIG_PATH"]).render(
        application_id=NAME,
        lookup=lambda _kind, _role, name: SimpleNamespace(target=_volumes()[name]),
    )
    command = env.from_string(declared["OPENCLOUD_COMMAND"]).render(
        OPENCLOUD_PROXY_CONFIG_PATH=f"{root}{proxy_config}"
    )
    return command.replace("$$", "$")


class TestStartRights(unittest.TestCase):
    def _image(self, folders: set[str]) -> Path:
        """
        Args:
            folders: the folders the command may write to; the rest of the
                image is read-only.

        Returns:
            The folder that stands for the root of the image.
        """
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        root, tools = Path(scratch.name, "image"), Path(scratch.name, "tools")
        tools.mkdir()
        (tools / "opencloud").symlink_to(OPENCLOUD)
        for folder in _open_folders():
            (root / folder.strip("/")).mkdir(parents=True, exist_ok=True)
        found = root.rglob("*")  # nocheck: project-walk  the fixture tempdir
        closed = [
            path
            for path in (root, *found)
            if not any(
                path.is_relative_to(root / folder.strip("/")) for folder in folders
            )
        ]
        for path in closed:
            path.chmod(0o555)
            self.addCleanup(path.chmod, 0o755)
        return root

    def _start(self, root: Path, proxy_config: str) -> subprocess.CompletedProcess:
        """
        Args:
            root: the folder that stands for the root of the image.
            proxy_config: the value of ``OPENCLOUD_PROXY_CONFIG``.

        Returns:
            The finished command.
        """
        return subprocess.run(
            ["/bin/sh", "-c", _command(root)],
            env={
                **os.environ,
                "PATH": f"{root.parent / 'tools'}:{os.environ['PATH']}",
                "STUB_IMAGE": str(root),
                "OPENCLOUD_PROXY_CONFIG": proxy_config,
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )

    @unprivileged
    def test_the_role_assignment_reaches_the_server_and_leaves_with_sso(self) -> None:
        root = self._image(_open_folders())
        with_sso = self._start(root, "role_assignment: fixture")
        self.assertEqual("role_assignment: fixture\n", with_sso.stdout, with_sso.stderr)
        self.assertEqual(0, with_sso.returncode)
        without = self._start(root, "")
        self.assertEqual("", without.stdout, without.stderr)
        self.assertEqual(0, without.returncode)

    @unprivileged
    def test_a_pod_without_one_of_its_volumes_does_not_serve_its_config(self) -> None:
        for name, folder in _volumes().items():
            with self.subTest(volume=name):
                root = self._image(_open_folders() - {folder})
                done = self._start(root, "role_assignment: fixture")
                self.assertNotIn("role_assignment", done.stdout)
                self.assertNotEqual("", done.stderr)


if __name__ == "__main__":
    unittest.main()
