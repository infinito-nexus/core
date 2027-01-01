# covers: roles/web-app-postmarks/** roles/sys-svc-compose/templates/** roles/sys-svc-container/templates/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path, PurePosixPath
from typing import Any

from tests.integration.infrastructure.kubernetes import _render, _translate
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-postmarks"
SERVICE = "postmarks"
BOOKMARKS = PurePosixPath("/app/.data/bookmarks.db")
CLUSTER = {"n1": "manager", "n2": "worker", "n3": "worker"}


def _servers(service: dict[str, Any]) -> list[str]:
    """
    Args:
        service: the service as the stack file declares it.

    Returns:
        The servers of ``CLUSTER`` on which Swarm may start the app.
    """
    placement = service["deploy"].get("placement") or {}
    rules = [rule.split() for rule in placement.get("constraints") or ()]
    return [
        name
        for name, role in CLUSTER.items()
        if all(
            ({"node.role": role}.get(key) == value) == (operator == "==")
            for key, operator, value in rules
        )
    ]


def _composed(mode: str) -> tuple[dict[str, str], int]:
    """
    Args:
        mode: ``compose`` or ``swarm``.

    Returns:
        The named volume behind each writable folder of the app, and how many
        copies of the app write to it at most, also while an update runs.
    """
    text = _render.templated_on(ROLE, ROLE_FILE_TEMPL_COMPOSE, mode, _render.HOSTS)
    model = load_yaml_str(text)
    service = model["services"][SERVICE]
    deploy = service.get("deploy") or {}
    order = (deploy.get("update_config") or {}).get("order")
    mounts = {}
    for item in service.get("volumes") or ():
        source, target, *options = item.split(":")
        if source in model["volumes"] and "ro" not in options:
            mounts[target] = source
    return mounts, deploy.get("replicas", 1) + (order == "start-first")


def _clustered() -> tuple[dict[str, str], int]:
    """
    Returns:
        The claim behind each writable folder of the pod, and how many pods
        write to it.
    """
    _, text, refused = _translate.translate((ROLE, 0))
    if refused:
        raise AssertionError(refused)
    (workload,) = (
        document
        for document in map(load_yaml_str, text.split("---\n"))
        if document["kind"] == "Deployment" and document["metadata"]["name"] == SERVICE
    )
    pod = workload["spec"]["template"]["spec"]
    claims = {
        volume["name"] for volume in pod["volumes"] if "persistentVolumeClaim" in volume
    }
    mounts = {
        mount["mountPath"]: mount["name"]
        for mount in pod["containers"][0]["volumeMounts"]
        if mount["name"] in claims and not mount["readOnly"]
    }
    return mounts, workload["spec"]["replicas"]


class _Server:
    """Keeps the named volumes, and gives every new container an empty image.

    Args:
        root: an empty folder.
        mounts: the named volume behind each folder of the container.
    """

    def __init__(self, root: Path, mounts: dict[str, str]) -> None:
        self.root = root
        self.mounts = mounts
        self.made = 0

    def container(self) -> Path:
        self.made += 1
        image = self.root / f"container-{self.made}"
        (image / BOOKMARKS.parent.relative_to("/")).mkdir(parents=True)
        for target, name in self.mounts.items():
            volume = self.root / "volumes" / name
            volume.mkdir(parents=True, exist_ok=True)
            at = image / PurePosixPath(target).relative_to("/")
            at.parent.mkdir(parents=True, exist_ok=True)
            if at.is_dir():
                at.rmdir()
            at.symlink_to(volume)
        return image / BOOKMARKS.relative_to("/")


class TestDataVolume(unittest.TestCase):
    def setUp(self) -> None:
        self.modes = {
            COMPOSE: _composed(COMPOSE),
            SWARM: _composed(SWARM),
            KUBERNETES: _clustered(),
        }

    def test_a_new_container_finds_the_bookmarks_of_the_old_one(self) -> None:
        for mode, (mounts, _) in self.modes.items():
            with self.subTest(mode), tempfile.TemporaryDirectory() as scratch:
                server = _Server(Path(scratch), mounts)
                server.container().write_text("a bookmark")
                found = server.container()
                self.assertTrue(found.is_file(), "the bookmarks are gone")
                self.assertEqual("a bookmark", read_text(str(found)))

    def test_swarm_restarts_the_app_only_where_its_bookmarks_lie(self) -> None:
        text = _render.templated_on(ROLE, ROLE_FILE_TEMPL_COMPOSE, SWARM, _render.HOSTS)
        allowed = _servers(load_yaml_str(text)["services"][SERVICE])
        with tempfile.TemporaryDirectory() as scratch:
            servers = {
                name: _Server(Path(scratch) / name, self.modes[SWARM][0])
                for name in allowed
            }
            servers[allowed[0]].container().write_text("a bookmark")
            for name, server in servers.items():
                with self.subTest(name):
                    found = server.container()
                    self.assertTrue(found.is_file(), "it starts with an empty volume")

    def test_the_guard_looks_where_the_compose_file_points(self) -> None:
        text = _render.templated(ROLE, ROLE_FILE_TEMPL_COMPOSE, COMPOSE)
        model = load_yaml_str(text)
        ((target, volume),) = self.modes[COMPOSE][0].items()
        container = model["services"][SERVICE]["container_name"]
        for name, mode, expected in (
            ("POSTMARKS_CONTAINER", COMPOSE, container),
            ("POSTMARKS_DATA_VOLUME", COMPOSE, model["volumes"][volume]["name"]),
            ("POSTMARKS_DATA_DIR", COMPOSE, target),
            ("POSTMARKS_SERVICE", SWARM, f"{SERVICE}_{SERVICE}"),
        ):
            with self.subTest(name):
                asked = _render.trust_as_template(f"{{{{ {name} }}}}")
                found = _render._templar(ROLE, 0, mode).template(asked)
                self.assertEqual(expected, found)

    def test_one_copy_writes_the_bookmarks(self) -> None:
        for mode, (_, copies) in self.modes.items():
            with self.subTest(mode):
                self.assertEqual(1, copies)


if __name__ == "__main__":
    unittest.main()
