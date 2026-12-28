# covers: roles/web-app-flowise/files/shell/rescue_home.sh roles/web-app-flowise/meta/services.yml roles/web-app-flowise/meta/volumes.yml roles/web-app-flowise/tasks/utils/stack/stage.yml roles/web-app-flowise/vars/main.yml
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

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)

APPLICATION_ID = "web-app-flowise"
ROLE = PROJECT_ROOT / "roles" / APPLICATION_ID
STAND_IN = Path(__file__).parent / "fixtures" / "container.sh"
CONTAINER = "flowise"
SERVICE = "flowise_flowise"
VOLUME = "flowise_flowise_data"
DATA_DIR = "/home/node/.flowise"
V17_DATA_DIR = "/root/.flowise"
UPLOAD = "storage/org/flow/upload.pdf"
OWNER = f"{os.getuid()}:{os.getgid()}"


def _lookup(mode: str, name: str, _application_id: str, key: str) -> object:
    """Answer the lookups the arguments of the rescue are built from.

    Args:
        mode: how the host deploys, ``compose`` or ``swarm``.
        name: the lookup plugin, ``volume`` or ``container_service``.
        _application_id: the role, always this one.
        key: the volume or the service the plugin is asked for.
    """
    if name == "volume":
        volume = load_yaml_any(str(ROLE / ROLE_FILE_META_VOLUMES))[key]
        return {"name": key, "target": volume["mounts"][0]["target"]}
    if mode == "swarm":
        return SERVICE
    return load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))[key]["name"]


def _rescue_command(mode: str) -> list[str]:
    """
    Args:
        mode: how the host deploys, ``compose`` or ``swarm``, or ``node`` for one node of a swarm.

    Returns:
        The command line the stage of the role runs there.
    """
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False, default=False),
    )
    deployment = "swarm" if mode == "node" else mode
    environment.globals["lookup"] = partial(_lookup, deployment)
    environment.filters.update(path_join=path_join, quote=quote)
    names = ("FLOWISE_SERVICE", "FLOWISE_DATA_DIR", "FLOWISE_DATA_VOLUME")
    declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    context = {
        "DEPLOYMENT_MODE": deployment,
        "application_id": APPLICATION_ID,
        "entity_name": CONTAINER,
        "role_path": str(ROLE),
    }
    values = {
        name: environment.from_string(declared[name]).render(context) for name in names
    }
    stage = load_yaml_any(str(ROLE / "tasks/utils/stack/stage.yml"))
    whole, per_node = (
        task
        for entry in stage
        for task in entry.get("block", [entry])
        if "ansible.builtin.script" in task
    )
    script = per_node if mode == "node" else whole
    command = environment.from_string(script["ansible.builtin.script"]["cmd"])
    return ["bash", *shlex.split(command.render(context | values))]


class TestRescueHome(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.host = Path(folder.name)
        self.box = self.host / "containers" / CONTAINER
        self.volume = self.host / "volumes" / VOLUME
        self.volume.mkdir(parents=True)
        (self.host / "services").mkdir()
        self.log = self.host / "calls.log"
        self.log.touch()
        self.bin = self.host / "bin"
        self.bin.mkdir()
        (self.bin / "container").symlink_to(STAND_IN)

    def _write(self, root: Path, files: dict[str, str]) -> None:
        for name, content in files.items():
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)

    def _service(self, target: str, replicas: str, states: str) -> None:
        """Leave the swarm service of the previous deploy in the cluster.

        Args:
            target: the directory its volume is mounted at.
            replicas: how many tasks it asks for.
            states: the current state of every task, one line each.
        """
        self._write(
            self.host / "services" / SERVICE,
            {"targets": f"{target}\n", "replicas": f"{replicas}\n", "states": states},
        )

    def _task(self, task: str, mounts: dict[str, str], layer: dict[str, str]) -> Path:
        """Leave a running container of the swarm service on the node.

        Args:
            task: the name of the container.
            mounts: the volume behind every mount point.
            layer: the files Flowise wrote below its home, outside every volume.

        Returns:
            The directory that stands for the container.
        """
        self.box = self.host / "containers" / task
        self._container(mounts, layer)
        self._write(self.box, {"service": f"{SERVICE}\n"})
        return self.box

    def _container(self, mounts: dict[str, str], layer: dict[str, str]) -> None:
        """Leave a container of the previous deploy on the host.

        Args:
            mounts: the volume behind every mount point.
            layer: the files Flowise wrote below its home, outside every volume.
        """
        lines = "".join(f"{target} {name}\n" for target, name in mounts.items())
        self._write(self.box, {"image": "sha256:old\n", "mounts": lines})
        (self.box / "layer").mkdir()
        self._write(self.box / "layer" / DATA_DIR.lstrip("/"), layer)

    def _rescue(self, mode: str, failing: str) -> subprocess.CompletedProcess[str]:
        """Run the rescue the way the stage of the role does.

        Args:
            mode: how the host deploys, ``compose`` or ``swarm``, or ``node`` for one node of a swarm.
            failing: the subcommand of the container CLI that ends with an error, empty for none.
        """
        parts = _rescue_command(mode)
        return subprocess.run(
            [OWNER if part == "node:node" else part for part in parts],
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

    def _volume_files(self) -> dict[str, str]:
        found = {}
        for path in self.volume.rglob("*"):  # nocheck: project-walk tempdir
            if path.is_file():
                name = str(path.relative_to(self.volume))
                found[name] = path.read_text()  # nocheck: cache-read tempdir
        return found

    def _calls(self, subcommand: str) -> list[str]:
        lines = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        return [line for line in lines if line.startswith(f"{subcommand} ")]

    def test_uploads_of_a_release_17_container_reach_the_volume(self) -> None:
        self._write(self.volume, {"storage/old/older.pdf": "from the volume"})
        self._container({V17_DATA_DIR: VOLUME}, {UPLOAD: "from the container"})

        result = self._rescue("compose", "")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "RESCUED")
        self.assertEqual(
            self._volume_files(),
            {
                "storage/old/older.pdf": "from the volume",
                UPLOAD: "from the container",
            },
        )

    def test_the_container_stops_before_its_files_are_read(self) -> None:
        self._container({V17_DATA_DIR: VOLUME}, {UPLOAD: "from the container"})

        self._rescue("compose", "")

        calls = self.log.read_text().splitlines()  # nocheck: cache-read tempdir
        stop = calls.index(f"stop {CONTAINER}")
        self.assertLess(stop, calls.index(self._calls("cp")[0]))

    def test_a_volume_without_new_uploads_only_changes_its_owner(self) -> None:
        self._write(self.volume, {UPLOAD: "from the volume"})
        self._container({V17_DATA_DIR: VOLUME}, {})

        result = self._rescue("compose", "")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self._volume_files(), {UPLOAD: "from the volume"})
        self.assertEqual(self._calls("cp"), [])
        self.assertIn(f"-R {OWNER} {DATA_DIR}", self._calls("run")[-1])

    def test_a_second_deploy_leaves_container_and_volume_alone(self) -> None:
        self._write(self.volume, {UPLOAD: "from the volume"})
        self._container({DATA_DIR: VOLUME}, {UPLOAD: "hidden by the mount"})

        result = self._rescue("compose", "")

        self.assertEqual(result.stdout.strip(), "MOUNTED")
        self.assertEqual(self._volume_files(), {UPLOAD: "from the volume"})
        self.assertFalse((self.box / "stopped").exists())

    def test_a_first_installation_has_nothing_to_rescue(self) -> None:
        result = self._rescue("compose", "")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "ABSENT")

    def test_a_container_without_the_volume_stops_the_deploy_untouched(self) -> None:
        self._container({V17_DATA_DIR: "renamed_by_hand"}, {UPLOAD: "only copy"})

        result = self._rescue("compose", "")

        self.assertEqual(result.returncode, 1)
        self.assertIn(DATA_DIR, result.stderr)
        self.assertEqual(self._volume_files(), {})
        self.assertFalse((self.box / "stopped").exists())

    def test_a_failing_command_stops_the_deploy_and_the_next_one_finishes(self) -> None:
        self._container({V17_DATA_DIR: VOLUME}, {UPLOAD: "only copy"})

        for failing in ("ps", "inspect", "stop", "diff", "cp", "run"):
            with self.subTest(failing=failing):
                result = self._rescue("compose", failing)

                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertFalse((self.box / "stopped").exists())

        self.assertEqual(self._rescue("compose", "").stdout.strip(), "RESCUED")
        self.assertEqual(self._volume_files(), {UPLOAD: "only copy"})

    def test_a_container_that_lies_stopped_is_rescued_too(self) -> None:
        self._container({V17_DATA_DIR: VOLUME}, {UPLOAD: "only copy"})
        (self.box / "stopped").touch()

        self.assertEqual(self._rescue("compose", "").stdout.strip(), "RESCUED")
        self.assertEqual(self._volume_files(), {UPLOAD: "only copy"})

    def test_the_stack_host_tells_what_the_nodes_have_to_do(self) -> None:
        self.assertEqual(self._rescue("swarm", "").stdout.strip(), "ABSENT")

        for target, replicas, states, answer in (
            (DATA_DIR, "1", "Running 2 minutes ago\n", "MOUNTED"),
            (V17_DATA_DIR, "1", "Running 2 minutes ago\n", "OUTDATED"),
            (V17_DATA_DIR, "0", "", "ABSENT"),
        ):
            with self.subTest(target=target, replicas=replicas):
                self._service(target, replicas, states)

                result = self._rescue("swarm", "")

                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.strip(), answer)

    def test_a_release_17_service_without_a_running_task_stops_the_deploy(self) -> None:
        self._service(V17_DATA_DIR, "1", "Preparing 5 seconds ago\n")

        result = self._rescue("swarm", "")

        self.assertEqual(result.returncode, 1)
        self.assertIn(SERVICE, result.stderr)
        self.assertIn(DATA_DIR, result.stderr)

    def test_a_node_carries_the_uploads_of_every_replica_and_lets_them_run(
        self,
    ) -> None:
        mounts = {V17_DATA_DIR: VOLUME}
        boxes = [
            self._task(f"{SERVICE}.{slot}", mounts, {f"storage/{slot}.pdf": slot})
            for slot in ("1", "2")
        ]

        result = self._rescue("node", "")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(), ["RESCUED", "RESCUED"])
        self.assertEqual(
            self._volume_files(), {"storage/1.pdf": "1", "storage/2.pdf": "2"}
        )
        self.assertEqual(len(self._calls("pause")), 2)
        for box in boxes:
            self.assertFalse((box / "paused").exists())
            self.assertFalse((box / "stopped").exists())

    def test_a_container_swarm_replaced_after_a_restart_gives_its_uploads_too(
        self,
    ) -> None:
        mounts = {V17_DATA_DIR: VOLUME}
        old = self._task(
            f"{SERVICE}.1.a", mounts, {UPLOAD: "older", "storage/old.pdf": "old"}
        )
        (old / "stopped").touch()
        self._task(f"{SERVICE}.1.b", mounts, {UPLOAD: "newer"})

        result = self._rescue("node", "")

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(
            self._volume_files(), {UPLOAD: "newer", "storage/old.pdf": "old"}
        )
        self.assertEqual(self._calls("pause"), [f"pause {SERVICE}.1.b"])
        self.assertEqual(self._calls("start"), [])

    def test_a_node_without_a_container_of_the_service_changes_nothing(self) -> None:
        self._container({V17_DATA_DIR: VOLUME}, {UPLOAD: "of another deploy"})

        self.assertEqual(self._rescue("node", "").stdout.strip(), "ABSENT")
        self.assertEqual(self._volume_files(), {})

    def test_a_node_without_the_volume_stops_the_deploy_untouched(self) -> None:
        self._task(SERVICE, {V17_DATA_DIR: "renamed_by_hand"}, {UPLOAD: "only copy"})

        result = self._rescue("node", "")

        self.assertEqual(result.returncode, 1)
        self.assertEqual(self._calls("pause"), [])

    def test_a_failing_copy_on_a_node_leaves_the_container_running(self) -> None:
        box = self._task(SERVICE, {V17_DATA_DIR: VOLUME}, {UPLOAD: "only copy"})

        for failing in ("diff", "cp", "run"):
            with self.subTest(failing=failing):
                self.assertNotEqual(self._rescue("node", failing).returncode, 0)
                self.assertFalse((box / "paused").exists())

        self.assertEqual(self._rescue("node", "").stdout.strip(), "RESCUED")
        self.assertEqual(self._volume_files(), {UPLOAD: "only copy"})


if __name__ == "__main__":
    unittest.main()
