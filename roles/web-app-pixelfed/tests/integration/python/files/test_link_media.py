# covers: roles/web-app-pixelfed/files/shell/link_media.sh roles/web-app-pixelfed/meta/volumes.yml roles/web-app-pixelfed/tasks/utils/stack/stage.yml roles/web-app-pixelfed/vars/main.yml
"""A new Pixelfed container serves the media of the volume before any deploy touches it."""

from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from ansible.plugins.filter.core import path_join
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

ROLE = PROJECT_ROOT / "roles/web-app-pixelfed"
IMAGE_ENTRYPOINT = Path(__file__).parent / "fixtures" / "image_entrypoint.sh"
APP = "var/www/html"
PHOTO = "m/_v2/1/photo.jpg"


def _lookup(kind: str, *terms: str) -> str:
    """
    Args:
        kind: name of the lookup plugin, ``path_absolute`` or ``container``.
        terms: arguments of the lookup.

    Returns:
        The file in the checkout, or a host path that names the lookup.
    """
    if kind == "path_absolute":
        return str(PROJECT_ROOT / terms[0])
    return "/" + "/".join((kind, *terms))


def _render(text: str) -> str:
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
        keep_trailing_newline=True,
    )
    environment.filters["path_join"] = path_join
    return environment.from_string(text).render(
        application_id=ROLE.name, lookup=_lookup, FILE_PHP_HARDENING_INI="/hardening"
    )


def _staged_files() -> dict[str, str]:
    """
    Returns:
        Path in the Pixelfed container mapped to the text the deploy stages for it.
    """
    targets = {
        _render(volume["source"]): mount["target"]
        for volume in load_yaml_any(ROLE / ROLE_FILE_META_VOLUMES).values()
        if volume["type"] == "config"
        for mount in volume["mounts"]
        if mount["service"] == "pixelfed"
    }
    variables = load_yaml_any(ROLE / ROLE_FILE_VARS_MAIN)
    templates = [
        entry
        for task in load_yaml_any(ROLE / "tasks/utils/stack/stage.yml")
        for entry in task.get("vars", {}).get("role_templates", [])
    ]
    return {
        targets[_render(variables[entry["dest"].strip("{} ")])]: read_text(
            _render(entry["src"])
        )
        for entry in templates
    }


class TestLinkMedia(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.volume = self.root / "volume"
        photo = self.volume / "app/public" / PHOTO
        photo.parent.mkdir(parents=True)
        photo.write_text("photo of an earlier year", encoding="utf-8")

    def _new_container(self, name: str) -> Path:
        """
        Args:
            name: folder that stands for the file system of the container.

        Returns:
            The file system of a container as the image and the mounts make it.
        """
        container = self.root / name
        (container / APP / "public").mkdir(parents=True)
        (container / APP / "storage").symlink_to(self.volume)
        (container / "etc/entrypoint.d").mkdir(parents=True)
        for target, text in _staged_files().items():
            file = Path(f"{container}{target}")
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text, encoding="utf-8")
            file.chmod(0o444)
        return container

    def _start(self, container: Path) -> None:
        completed = subprocess.run(
            ["sh", str(IMAGE_ENTRYPOINT), str(container)],
            capture_output=True,
            check=False,
            env={**os.environ, "APP_BASE_DIR": str(container / APP)},
            text=True,
            timeout=30,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def _served(self, container: Path) -> str:
        photo = container / APP / "public/storage" / PHOTO
        self.assertTrue(photo.is_file(), "the container serves no media")
        return photo.read_text(encoding="utf-8")  # nocheck: cache-read tempdir

    def test_a_new_container_serves_old_media_without_a_deploy(self) -> None:
        for name in ("first", "second"):
            container = self._new_container(name)
            self._start(container)
            self.assertEqual(self._served(container), "photo of an earlier year")

    def test_a_restart_keeps_the_link(self) -> None:
        container = self._new_container("first")
        self._start(container)
        self._start(container)
        self.assertEqual(self._served(container), "photo of an earlier year")
        self.assertEqual(
            sorted(path.name for path in (self.volume / "app/public").iterdir()), ["m"]
        )


if __name__ == "__main__":
    unittest.main()
