# covers: roles/web-app-bluesky/** tests/integration/infrastructure/kubernetes/_render.py utils/kubernetes/**
"""The pod of the PDS checks its data and mounts only what a cluster can hold."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

from tests.integration.infrastructure.kubernetes import _render
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import dump_yaml, load_yaml_str
from utils.modes import KUBERNETES

ROLE = "web-app-bluesky"
STAGE = _render.ROLES / ROLE / "tasks/utils/pds_guard_stage.yml"
PLAYBOOK = Path(sys.executable).with_name("ansible-playbook")
INDEX = Path(__file__).with_name("fixtures") / "pds_index.js"
VERSION = "1.2.3"
APP = {
    "index.js": read_text(str(INDEX)),
    "node_modules/@atproto/pds/package.json": f'{{"version": "{VERSION}"}}',
    "node_modules/better-sqlite3/index.js": "",
}


def _pds() -> dict[str, Any]:
    """
    Returns:
        The service ``pds`` as a deploy into a cluster renders it.
    """
    _, _, result = _render.render((ROLE, 1))
    if "error" in result:
        raise AssertionError(result["error"])
    return load_yaml_str(result["text"])["services"]["pds"]


def _mounts(service: dict[str, Any]) -> dict[str, str]:
    """
    Args:
        service: a rendered Compose service.

    Returns:
        The source of each mount by its path in the container.
    """
    parts = (entry.split(":") for entry in service["volumes"])
    return {target: source for source, target, *_ in parts}


def _stage(folder: Path, root: Path) -> None:
    """
    Args:
        folder: receives what the role stages for the guard.
        root: an empty folder for the play.
    """
    (root / "files").symlink_to(_render.ROLES / ROLE / "files")
    play = {
        "hosts": "localhost",
        "connection": "local",
        "gather_facts": False,
        "vars": {"BLUESKY_PDS_GUARD_DIR": str(folder)},
        "tasks": [{"ansible.builtin.include_tasks": str(STAGE)}],
    }
    dump_yaml(root / "play.yml", [play])
    done = subprocess.run(
        [str(PLAYBOOK), "-i", "localhost,", str(root / "play.yml")],
        cwd=str(PROJECT_ROOT),
        env={
            **os.environ,
            "ANSIBLE_CONFIG": str(PROJECT_ROOT / "ansible.cfg"),
            "ANSIBLE_HOME": str(root / "ansible-home"),
            "ANSIBLE_LOCAL_TEMP": str(root / "ansible-local"),
            "ANSIBLE_REMOTE_TEMP": str(root / "ansible-remote"),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        raise AssertionError(done.stdout + done.stderr)


class TestPdsInTheCluster(unittest.TestCase):
    pds: ClassVar[dict[str, Any]] = {}

    @classmethod
    def setUpClass(cls) -> None:
        cls.pds = _pds()

    def test_no_mount_holds_a_file_the_role_downloads(self) -> None:
        templar = _render._templar(ROLE, 1, KUBERNETES)
        downloaded = templar.template(
            _render.trust_as_template("{{ BLUESKY_PDSADMIN_FILE }}")
        )
        self.assertNotIn(downloaded, _mounts(self.pds).values())

    @unittest.skipUnless(
        shutil.which("node") and PLAYBOOK.is_file(), "node and ansible are required"
    )
    def test_the_pod_checks_its_data_and_then_starts_the_pds(self) -> None:
        mounts = _mounts(self.pds)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, text in APP.items():
                (root / "app" / name).parent.mkdir(parents=True, exist_ok=True)
                (root / "app" / name).write_text(text)
            (root / "play").mkdir()
            _stage(root / "guard", root / "play")
            places = {
                target: root / ("guard" if source.startswith("/") else "data")
                for target, source in mounts.items()
            }
            (root / "data").mkdir()
            command = self.pds["command"]
            for target, place in places.items():
                command = [part.replace(target, str(place)) for part in command]
            done = subprocess.run(
                command, cwd=root / "app", capture_output=True, text=True, check=False
            )
            self.assertEqual(0, done.returncode, done.stderr)
            self.assertIn("the PDS starts", done.stdout)
            self.assertEqual(
                VERSION, read_text(str(root / "data/infinito-pds-version")).strip()
            )


if __name__ == "__main__":
    unittest.main()
