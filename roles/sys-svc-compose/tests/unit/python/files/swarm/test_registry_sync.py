import importlib.util
import json
import tempfile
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

        def fake_run(cmd: list[str], timeout: int = 600) -> int:
            calls.append(cmd)
            return 0

        with tempfile.TemporaryDirectory() as td:
            cf = Path(td) / "compose.yml"
            dump_yaml(cf, {"services": services})
            if pushed is not None:
                (Path(td) / ".pushed-images.json").write_text(json.dumps(pushed))
            with (
                patch.object(self.m, "run", side_effect=fake_run),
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
        self.assertIn(["docker", "push", img], calls)
        rmi = [c for c in calls if c[:2] == ["docker", "rmi"]]
        self.assertEqual(rmi, [])

    def test_pulled_external_is_removed_after_push(self) -> None:
        """A mirrored external is dropped from the engine store after the push so
        it is not double-stored (engine + registry) on constrained runners."""
        calls = self._sync({"web": {"image": f"{PREFIX}nginx:1.25"}})
        self.assertIn(["docker", "rmi", f"{PREFIX}nginx:1.25", "nginx:1.25"], calls)

    def test_shared_external_removed_once(self) -> None:
        """Two services referencing the same external yield a single rmi pair."""
        calls = self._sync(
            {
                "a": {"image": "nginx:1.25"},
                "b": {"image": "nginx:1.25"},
            }
        )
        rmi = [c for c in calls if c[:2] == ["docker", "rmi"]]
        self.assertEqual(rmi, [["docker", "rmi", f"{PREFIX}nginx:1.25", "nginx:1.25"]])

    def test_a_shared_external_is_pulled_and_pushed_once(self) -> None:
        calls = self._sync(
            {
                "a": {"image": "nginx:1.25"},
                "b": {"image": "nginx:1.25"},
                "c": {"image": "redis:8"},
            }
        )
        self.assertEqual(calls.count(["docker", "pull", "nginx:1.25"]), 1)
        self.assertEqual(calls.count(["docker", "push", f"{PREFIX}nginx:1.25"]), 1)
        self.assertIn(["docker", "push", f"{PREFIX}redis:8"], calls)

    def test_a_failed_pull_fails_the_sync(self) -> None:
        def failing_run(cmd: list[str], timeout: int = 600) -> int:
            return 1 if cmd[:2] == ["docker", "pull"] else 0

        with tempfile.TemporaryDirectory() as td:
            cf = Path(td) / "compose.yml"
            dump_yaml(cf, {"services": {"a": {"image": "nginx:1.25"}}})
            with (
                patch.object(self.m, "run", side_effect=failing_run),
                patch.object(self.m, "manifest_exists", return_value=False),
                self.assertRaises(RuntimeError),
            ):
                self.m.sync(compose_file=cf, prefix=PREFIX)

    def test_real_upstream_image_is_still_pulled(self) -> None:
        """A prefixed image with a genuine upstream (not locally built) must
        still be pulled + retagged; the de-prefix must not over-skip."""
        calls = self._sync({"web": {"image": f"{PREFIX}nginx:1.25"}})
        self.assertIn(["docker", "pull", "nginx:1.25"], calls)
        self.assertIn(["docker", "tag", "nginx:1.25", f"{PREFIX}nginx:1.25"], calls)

    def test_already_in_registry_is_not_repulled(self) -> None:
        """If the prefixed image already has a manifest in the registry, it is
        neither pulled nor re-pushed."""
        img = f"{PREFIX}nginx:1.25"
        calls = self._sync({"web": {"image": img}}, manifest=lambda i: True)
        self.assertNotIn(["docker", "pull", "nginx:1.25"], calls)
        self.assertNotIn(["docker", "push", img], calls)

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

    def _seed(self, argv_images: list[str], *, manifest=lambda img: False):
        import sys

        calls: list[list[str]] = []

        def fake_run(cmd: list[str], timeout: int = 600) -> int:
            calls.append(cmd)
            return 0

        argv = ["swarm_registry_sync.py", "--registry-prefix", PREFIX]
        for image in argv_images:
            argv += ["--image", image]
        with (
            patch.object(sys, "argv", argv),
            patch.object(self.m, "run", side_effect=fake_run),
            patch.object(self.m, "manifest_exists", side_effect=manifest),
        ):
            rc = self.m.main()
        self.assertEqual(rc, 0)
        return calls

    def test_seed_mirrors_a_node_local_image_without_a_compose_file(self) -> None:
        img = f"{PREFIX}grafana/alloy:v1.23.0"
        calls = self._seed([img])
        self.assertEqual(
            calls,
            [
                ["docker", "pull", "grafana/alloy:v1.23.0"],
                ["docker", "tag", "grafana/alloy:v1.23.0", img],
                ["docker", "push", img],
                ["docker", "rmi", img, "grafana/alloy:v1.23.0"],
            ],
        )

    def test_seed_skips_an_image_already_in_the_registry(self) -> None:
        calls = self._seed(
            [f"{PREFIX}grafana/alloy:v1.23.0"], manifest=lambda img: True
        )
        self.assertEqual(calls, [])

    def test_seed_refuses_an_image_without_the_registry_prefix(self) -> None:
        with self.assertRaises(RuntimeError):
            self._seed(["grafana/alloy:v1.23.0"])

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
