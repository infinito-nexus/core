import importlib.util
import json
import subprocess
import tempfile
import tomllib
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from utils.cache.yaml import dump_yaml, load_yaml

from . import PROJECT_ROOT

PREFIX = "registry.example:5000/"


def _load_module(rel_path: str, name: str) -> ModuleType:
    path = PROJECT_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class TestSwarmRegistrySync(unittest.TestCase):
    def setUp(self) -> None:
        self.m = _load_module(
            "roles/sys-svc-compose/files/python/swarm/registry_sync.py",
            "swarm_registry_sync_mod",
        )

    def _sync(
        self,
        services: dict,
        *,
        prefix: str = PREFIX,
        manifest=lambda img: False,
        image_id: str = "sha256:new",
        pushed: dict | None = None,
    ):
        """Run sync() against a temp compose with docker mocked out; return the
        list of docker argv lists the script issued."""
        calls: list[list[str]] = []
        self.mirrored: list[str] = []

        def fake_run(cmd: list[str]) -> int:
            calls.append(cmd)
            return 0

        def fake_mirror(*, images: list[str], prefix: str, follow_tag: bool) -> None:
            self.mirrored.extend(images)

        with tempfile.TemporaryDirectory() as td:
            cf = Path(td) / "compose.yml"
            dump_yaml(cf, {"services": services})
            if pushed is not None:
                (Path(td) / ".pushed-images.json").write_text(json.dumps(pushed))
            with (
                patch.object(self.m, "run", side_effect=fake_run),
                patch.object(self.m, "mirror", side_effect=fake_mirror),
                patch.object(self.m, "manifest_exists", side_effect=manifest),
                patch.object(self.m, "local_image_id", return_value=image_id),
            ):
                rc = self.m.sync(compose_file=cf, prefix=prefix)
        self.assertEqual(rc, 0)
        return calls

    def _synced_services(self, services: dict, image_id: str) -> dict:
        with tempfile.TemporaryDirectory() as td:
            cf = Path(td) / "compose.yml"
            dump_yaml(cf, {"services": services})
            with (
                patch.object(self.m, "run", return_value=0),
                patch.object(self.m, "mirror"),
                patch.object(self.m, "manifest_exists", return_value=False),
                patch.object(self.m, "local_image_id", return_value=image_id),
            ):
                self.m.sync(compose_file=cf, prefix=PREFIX)
            return load_yaml(cf)["services"]

    def test_a_built_image_and_its_siblings_carry_the_local_image_id(self) -> None:
        services = self._synced_services(
            {
                "bookwyrm": {
                    "build": {"context": "."},
                    "image": "bookwyrm_custom:3.11-slim",
                },
                "worker": {"image": "bookwyrm_custom:3.11-slim"},
                "redis": {"image": "redis:8"},
            },
            image_id="sha256:rebuilt",
        )
        self.assertEqual(
            services["bookwyrm"]["labels"], {"infinito.image-id": "sha256:rebuilt"}
        )
        self.assertEqual(
            services["worker"]["labels"],
            {"infinito.image-id": "sha256:rebuilt"},
            "a sibling running the same tag must roll with the rebuilt image too",
        )
        self.assertNotIn("labels", services["redis"])

    def test_a_rebuild_under_the_same_tag_changes_the_label(self) -> None:
        services = self._synced_services(
            {
                "pretix": {
                    "build": {"context": "."},
                    "image": "pretix_custom:3.13",
                    "labels": ["keep=1", "infinito.image-id=sha256:old"],
                },
            },
            image_id="sha256:new",
        )
        self.assertEqual(
            services["pretix"]["labels"], ["keep=1", "infinito.image-id=sha256:new"]
        )

    def test_sibling_of_local_build_is_not_pulled(self) -> None:
        """daemon/websocket reference espocrm's already-prefixed build image
        without their own build:; that local-only ref must NOT be pulled from
        the registry (the espocrm_custom 'pull access denied' regression), and
        locally-built images must never be rmi'd (recovery/base images depend on
        them staying in the engine store)."""
        img = f"{PREFIX}espocrm_custom:latest"
        calls = self._sync(
            {
                "espocrm": {"build": {"context": "."}, "image": img},
                "daemon": {"image": img},
                "websocket": {"image": img},
            }
        )
        self.assertNotIn(["docker", "pull", "espocrm_custom:latest"], calls)
        self.assertEqual(self.mirrored, [])
        self.assertIn(["docker", "push", img], calls)
        rmi = [c for c in calls if c[:2] == ["docker", "rmi"]]
        self.assertEqual(rmi, [])

    def test_only_the_mirror_handles_an_external(self) -> None:
        for image in ("nginx:1.25", f"{PREFIX}nginx:1.25"):
            with self.subTest(image=image):
                calls = self._sync({"web": {"image": image}})
                self.assertEqual(self.mirrored, [f"{PREFIX}nginx:1.25"])
                self.assertEqual(calls, [])

    def test_a_held_external_is_still_checked_for_its_platforms(self) -> None:
        self._sync(
            {"web": {"image": f"{PREFIX}nginx:1.25"}}, manifest=lambda image: True
        )
        self.assertEqual(self.mirrored, [f"{PREFIX}nginx:1.25"])

    def test_a_registry_that_never_answers_counts_as_away(self) -> None:
        hang = subprocess.TimeoutExpired(cmd="docker", timeout=1)
        with patch.object(self.m.subprocess, "run", side_effect=hang):
            self.assertIsNone(self.m.buildx(["imagetools"], {}, 1))

    def test_the_builder_takes_the_route_of_the_daemon(self) -> None:
        config = tomllib.loads(
            self.m.buildkit_config(
                PREFIX, ["http://cache.example:5001/", "https://mirror.example/"]
            )
        )
        self.assertEqual(
            config["registry"],
            {
                "registry.example:5000": {"http": True},
                "cache.example:5001": {"http": True},
                "docker.io": {"mirrors": ["cache.example:5001", "mirror.example"]},
            },
        )

    def test_a_daemon_without_mirrors_yields_the_registry_alone(self) -> None:
        config = tomllib.loads(self.m.buildkit_config(PREFIX, []))
        self.assertEqual(config["registry"], {"registry.example:5000": {"http": True}})

    def test_a_built_image_is_pushed_only_when_its_id_changed(self) -> None:
        img = f"{PREFIX}mattermost_custom:13.7-slim"
        services = {"mattermost": {"build": {"context": "."}, "image": img}}
        push = ["docker", "push", img]
        for pushed, in_registry, expected in (
            ({img: "sha256:old"}, True, True),
            ({img: "sha256:new"}, True, False),
            ({img: "sha256:new"}, False, True),
            ({}, True, True),
        ):
            with self.subTest(pushed=pushed, in_registry=in_registry):
                calls = self._sync(
                    services,
                    manifest=lambda image, found=in_registry: found,
                    pushed=pushed,
                )
                self.assertEqual(push in calls, expected)

    def test_main_empty_prefix_short_circuits(self) -> None:
        """Compose mode passes an empty --registry-prefix; main() returns early
        and never touches docker."""
        import sys

        argv = ["swarm_registry_sync.py", "--chdir", "/x", "--registry-prefix", ""]
        with (
            patch.object(sys, "argv", argv),
            patch.object(self.m, "run") as run_mock,
        ):
            rc = self.m.main()
        self.assertEqual(rc, 0)
        run_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()
