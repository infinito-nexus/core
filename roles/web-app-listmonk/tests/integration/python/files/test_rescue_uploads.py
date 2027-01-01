# covers: roles/web-app-listmonk/files/shell/rescue_uploads.sh roles/web-app-listmonk/meta/services.yml roles/web-app-listmonk/meta/volumes.yml roles/web-app-listmonk/tasks/utils/stack/stage.yml roles/web-app-listmonk/vars/main.yml roles/web-app-flowise/tests/integration/python/files/fixtures/container.sh
from __future__ import annotations

import os
import shlex
import subprocess
import tempfile
import unittest
from functools import partial
from pathlib import Path

from ansible.plugins.filter.core import path_join, quote
from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.lookup.compose_volumes import compose_volumes
from plugins.lookup.container_volumes import container_volumes
from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)

APPLICATION_ID = "web-app-listmonk"
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
STAND_IN = (
    PROJECT_ROOT
    / "roles/web-app-flowise/tests/integration/python/files/fixtures/container.sh"
)
CONTAINER = "listmonk"
SERVICE = "listmonk_listmonk"
VOLUME = "listmonk_uploads"
UPLOADS = "/listmonk/uploads"
CONFIG = "/listmonk/config.toml"
APPLICATIONS = {APPLICATION_ID: {"services": {"listmonk": {}}}}


def _lookup(store: bool, storage: dict, mode: str, name: str, *terms: str) -> object:
    """Answer the lookups the role finds its uploads with.

    Args:
        store: whether an object store is deployed.
        storage: the storage of a swarm.
        mode: how the host deploys, ``compose`` or ``swarm``.
        name: the lookup plugin.
        terms: what the plugin is asked for.
    """
    if name == "objstore":
        return store
    if name == "compose_volumes":
        return compose_volumes(
            APPLICATIONS,
            APPLICATION_ID,
            deployment_mode=mode,
            storage=storage,
            dir_var_lib="/shared",
        )
    if name == "volume":
        mounts = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))[terms[1]]["mounts"]
        return {"target": mounts[0]["target"]}
    if name == "container_service" and mode == "swarm":
        return SERVICE
    return load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))[terms[1]]["name"]


def _environment(store: bool, storage: dict, mode: str) -> Environment:
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
    )
    environment.globals["lookup"] = partial(_lookup, store, storage, mode)
    environment.filters.update(
        path_join=path_join, quote=quote, bool=bool, from_yaml=load_yaml_str
    )
    return environment


def _mounts(store: bool) -> list[str]:
    """
    Args:
        store: whether an object store is deployed.

    Returns:
        The directories of the Listmonk container that lie in a volume.
    """
    environment = _environment(store, {}, "compose")
    block = container_volumes(
        APPLICATIONS,
        APPLICATION_ID,
        "listmonk",
        render_jinja=lambda text: environment.from_string(text).render(),
    )
    return [entry.split(":")[1] for entry in load_yaml_str(block).get("volumes", [])]


def _rescue_command(mode: str, storage: dict) -> list[str]:
    """
    Args:
        mode: how the host deploys, ``compose`` or ``swarm``.
        storage: the storage of a swarm.

    Returns:
        The command line the stage of the role runs on a node.
    """
    environment = _environment(False, storage, mode)
    declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    context = {
        "DEPLOYMENT_MODE": mode,
        "application_id": APPLICATION_ID,
        "role_path": str(ROLE),
    }
    volume = environment.compile_expression(
        declared["LISTMONK_UPLOADS_DECLARATION"].strip("{} ")
    )
    context["LISTMONK_UPLOADS_DECLARATION"] = volume(**context)
    for name in (
        "LISTMONK_SERVICE",
        "LISTMONK_UPLOADS_DIR",
        "LISTMONK_UPLOADS_STORAGE",
    ):
        context[name] = environment.from_string(declared[name]).render(context)
    stage = load_yaml_any(str(ROLE / "tasks/utils/stack/stage.yml"))
    script = next(
        task["ansible.builtin.script"]["cmd"]
        for part in stage[0]["block"]
        for task in part.get("block", [])
        if "ansible.builtin.script" in task
    )
    return ["bash", *shlex.split(environment.from_string(script).render(context))]


class TestRescueUploads(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.host = Path(folder.name)
        self.volume = self.host / "volumes" / VOLUME
        self.volume.mkdir(parents=True)
        self.log = self.host / "calls.log"
        self.log.touch()
        self.bin = self.host / "bin"
        self.bin.mkdir()
        (self.bin / "container").symlink_to(STAND_IN)

    def _container(self, name: str, mounts: list[str], uploads: dict[str, str]) -> Path:
        """Leave a container of the previous deploy on the host.

        Args:
            name: the name of the container.
            mounts: the directories inside it that lie outside.
            uploads: the pictures below its uploads, outside every volume.

        Returns:
            The directory that stands for the container.
        """
        box = self.host / "containers" / name
        layer = box / "layer"
        layer.mkdir(parents=True)
        (box / "image").write_text("sha256:old\n")
        (box / "mounts").write_text("".join(f"{path} any\n" for path in mounts))
        (box / "service").write_text(f"{SERVICE}\n")
        for picture, content in uploads.items():
            path = layer / UPLOADS.lstrip("/") / picture
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        return box

    def _rescue(
        self, mode: str, failing: str = "", storage: dict | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Run the rescue the way the stage of the role does.

        Args:
            mode: how the host deploys, ``compose`` or ``swarm``.
            failing: the subcommand of the container CLI that ends with an error.
            storage: the storage of a swarm, local when not given.
        """
        return subprocess.run(
            _rescue_command(mode, storage or {}),
            capture_output=True,
            text=True,
            check=False,
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "STUB_FAIL": failing,
                "STUB_HOST": str(self.host),
                "STUB_LOG": str(self.log),
            },
        )

    def _pictures(self) -> dict[str, str]:
        return {
            path.name: path.read_text()  # nocheck: cache-read tempdir
            for path in self.volume.iterdir()
        }

    def _calls(self, subcommand: str) -> list[str]:
        lines = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        return [line for line in lines if line.startswith(f"{subcommand} ")]

    def test_the_uploads_lie_in_a_volume_only_without_an_object_store(self) -> None:
        self.assertEqual(_mounts(store=False), [UPLOADS])
        self.assertEqual(_mounts(store=True), [])

    def test_a_picture_inside_the_old_container_reaches_the_volume(self) -> None:
        box = self._container(CONTAINER, [CONFIG], {"logo.png": "picture"})

        result = self._rescue("compose")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "RESCUED")
        self.assertEqual(self._pictures(), {"logo.png": "picture"})
        self.assertTrue((box / "stopped").exists())

    def test_the_container_stops_before_its_pictures_are_read(self) -> None:
        self._container(CONTAINER, [CONFIG], {"logo.png": "picture"})

        self._rescue("compose")

        calls = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        self.assertLess(
            calls.index(f"stop {CONTAINER}"), calls.index(self._calls("diff")[0])
        )

    def test_a_container_without_a_picture_keeps_running(self) -> None:
        box = self._container(CONTAINER, [CONFIG], {})

        self.assertEqual(self._rescue("compose").stdout.strip(), "EMPTY")
        self.assertFalse((box / "stopped").exists())
        self.assertEqual(self._calls("run"), [])

    def test_a_second_deploy_leaves_container_and_volume_alone(self) -> None:
        (self.volume / "logo.png").write_text("picture")
        box = self._container(
            CONTAINER, [CONFIG, UPLOADS], {"logo.png": "hidden by the mount"}
        )

        self.assertEqual(self._rescue("compose").stdout.strip(), "MOUNTED")
        self.assertEqual(self._pictures(), {"logo.png": "picture"})
        self.assertFalse((box / "stopped").exists())

    def test_a_first_installation_has_nothing_to_rescue(self) -> None:
        self.assertEqual(self._rescue("compose").stdout.strip(), "ABSENT")
        self.assertEqual(self._rescue("swarm").stdout.strip(), "ABSENT")

    def test_a_failing_command_stops_the_deploy_and_the_next_one_finishes(self) -> None:
        box = self._container(CONTAINER, [CONFIG], {"logo.png": "only copy"})

        for failing in ("ps", "inspect", "stop", "diff", "cp", "run"):
            with self.subTest(failing=failing):
                result = self._rescue("compose", failing)

                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertFalse((box / "stopped").exists())

        self.assertEqual(self._rescue("compose").stdout.strip(), "RESCUED")
        self.assertEqual(self._pictures(), {"logo.png": "only copy"})

    def test_a_swarm_node_gives_the_pictures_of_every_container(self) -> None:
        old = self._container(
            f"{SERVICE}.1.a", [CONFIG], {"logo.png": "older", "old.png": "old"}
        )
        (old / "stopped").touch()
        new = self._container(f"{SERVICE}.1.b", [CONFIG], {"logo.png": "newer"})

        result = self._rescue("swarm")

        self.assertEqual(result.stdout.split(), ["RESCUED", "RESCUED"], result.stderr)
        self.assertEqual(self._pictures(), {"logo.png": "newer", "old.png": "old"})
        self.assertFalse((new / "paused").exists())
        self.assertEqual(self._calls("start"), [])

    def test_a_swarm_with_shared_storage_gets_the_pictures_there(self) -> None:
        self._container(f"{SERVICE}.1.a", [CONFIG], {"logo.png": "picture"})
        self.volume = self.host / "volumes/shared" / VOLUME
        self.volume.mkdir(parents=True)

        result = self._rescue("swarm", storage={"backend": "nfs"})

        self.assertEqual(result.stdout.strip(), "RESCUED", result.stderr)
        self.assertEqual(self._pictures(), {"logo.png": "picture"})
        self.assertIn(
            f"--mount type=bind,src=/shared/{VOLUME},dst={UPLOADS}",
            self._calls("run")[0],
        )


if __name__ == "__main__":
    unittest.main()
