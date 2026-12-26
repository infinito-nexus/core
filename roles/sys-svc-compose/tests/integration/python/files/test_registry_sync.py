# covers: roles/sys-svc-compose/files/python/swarm/registry_sync.py roles/sys-svc-compose/tests/integration/python/files/fixtures/_registry_docker.py
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.yaml import dump_yaml, load_yaml

from . import PROJECT_ROOT
from .fixtures._registry_docker import digest_of, published

SCRIPT = PROJECT_ROOT / "roles/sys-svc-compose/files/python/swarm/registry_sync.py"
FAKE_DOCKER = Path(__file__).parent / "fixtures" / "_registry_docker.py"
REGISTRY = "manager.example:5000"
UPSTREAM = "nginx:1.25"
MIRRORED = f"{REGISTRY}/{UPSTREAM}"
BUILT = "shop_custom:2.0"
X86 = {"Architecture": "x86_64", "OS": "linux"}
ARM = {"Architecture": "aarch64", "OS": "linux"}


def entry(name: str, build: str) -> dict:
    """
    Args:
        name: ``os/architecture`` or ``os/architecture/variant``.
        build: sets the digest apart from another build of the same tag.

    Returns:
        A manifest descriptor as an index holds it.
    """
    system, architecture, *variant = name.split("/")
    platform = {"os": system, "architecture": architecture}
    if variant:
        platform["variant"] = variant[0]
    return {"digest": f"sha256:{name}{build}", "platform": platform}


AMD64, ARM64 = entry("linux/amd64", "-1"), entry("linux/arm64/v8", "-1")
ARM_V7, S390X = entry("linux/arm/v7", "-1"), entry("linux/s390x", "-1")
AMD64_V3 = entry("linux/amd64/v3", "-1")
PROOF = entry("unknown/unknown", "-1")
MACHINE_NAME, UNNAMED = entry("linux/x86_64", "-1"), entry("/", "-1")
OFFERED = {"manifests": [AMD64, AMD64_V3, PROOF, ARM_V7, ARM64, S390X]}
BOTH = {"manifests": [AMD64, ARM64]}


class RegistryCase(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "docker").symlink_to(FAKE_DOCKER)
        self.proxies: dict[str, str] = {}
        self.state = {
            "nodes": {"manager": X86, "worker": X86},
            "registries": published(UPSTREAM, OFFERED),
            "local": {BUILT: AMD64},
            "route": {"mirrors": None, "http": "", "https": "", "no": ""},
            "upstream_away": False,
            "failing": "",
            "referrers": False,
        }

    def run_script(self, *target: str) -> subprocess.CompletedProcess[str]:
        """Run the script against the stubbed docker and keep what it left.

        Args:
            target: what to mirror, ``--chdir <dir>`` or ``--image <ref>``.

        Returns:
            The finished script; ``self.state`` and ``self.calls`` hold the
            registries and the docker commands after it.
        """
        state, log = self.root / "state.json", self.root / "docker.log"
        self.state["requests"] = []
        state.write_text(json.dumps(self.state))
        log.write_text("")
        done = subprocess.run(
            [sys.executable, str(SCRIPT), "--registry-prefix", f"{REGISTRY}/", *target],
            env={
                "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}",
                "STUB_STATE": str(state),
                "STUB_LOG": str(log),
                "STUB_REGISTRY": REGISTRY,
                **self.proxies,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        self.state = json.loads(state.read_text())  # nocheck: cache-read  stub state
        self.calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
        return done

    def deploy(self, image: str) -> subprocess.CompletedProcess[str]:
        dump_yaml(self.root / "compose.yml", {"services": {"web": {"image": image}}})
        return self.run_script("--chdir", str(self.root))

    def assert_deployed(self, image: str) -> str:
        done = self.deploy(image)
        self.assertEqual(done.returncode, 0, done.stderr)
        return done.stderr

    def hold(self, reference: str, manifest: dict) -> None:
        self.state["registries"] |= published(reference, manifest)

    def held(self, reference: str) -> dict:
        return self.state["registries"][reference]

    def upstream_requests(self) -> list[str]:
        return [r for r in self.state["requests"] if not r.startswith(f"{REGISTRY}/")]

    def buildx_calls(self) -> list[str]:
        return [call for call in self.calls if call.startswith("buildx ")]

    def copies(self) -> list[str]:
        return [call for call in self.calls if " imagetools create " in call]


class TestAClusterWithOnePlatform(RegistryCase):
    def test_a_new_tag_arrives_without_buildx_and_leaves_the_local_store(self) -> None:
        self.assert_deployed(UPSTREAM)
        self.assertEqual(self.held(MIRRORED), AMD64)
        self.assertEqual(self.buildx_calls(), [])
        self.assertEqual(self.upstream_requests(), [UPSTREAM])
        self.assertEqual(list(self.state["local"]), [BUILT])
        services = load_yaml(self.root / "compose.yml")["services"]
        self.assertEqual(services["web"]["image"], MIRRORED)

    def test_the_next_deploy_asks_no_upstream(self) -> None:
        for manifest in (AMD64, OFFERED, MACHINE_NAME, UNNAMED):
            with self.subTest(manifest=manifest):
                self.hold(MIRRORED, manifest)
                self.assert_deployed(MIRRORED)
                self.assertEqual(self.upstream_requests(), [])
                self.assertEqual(self.buildx_calls(), [])
                self.assertEqual(self.held(MIRRORED), manifest)

    def test_a_tag_of_another_platform_is_replaced(self) -> None:
        self.hold(MIRRORED, ARM64)
        self.assert_deployed(MIRRORED)
        self.assertEqual(self.held(MIRRORED), AMD64)

    def test_the_old_tag_stays_while_the_upstream_is_away(self) -> None:
        self.hold(MIRRORED, ARM64)
        self.state["upstream_away"] = True
        log = self.assert_deployed(MIRRORED)
        self.assertIn(f"{MIRRORED} lacks linux/amd64", log)
        self.assertIn(f"keep {MIRRORED}", log)
        self.assertEqual(self.held(MIRRORED), ARM64)

    def test_a_missing_tag_fails_the_deploy_while_the_upstream_is_away(self) -> None:
        self.state["upstream_away"] = True
        done = self.deploy(MIRRORED)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn(UPSTREAM, done.stderr)

    def test_a_step_that_fails_stops_the_deploy(self) -> None:
        built = {"shop": {"build": {"context": "."}, "image": BUILT}}
        for services in ({"web": {"image": UPSTREAM}}, built):
            for failing in ("tag ", "push "):
                with self.subTest(services=services, failing=failing):
                    self.state["failing"] = failing
                    stale = {MIRRORED: S390X, f"{REGISTRY}/{BUILT}": S390X}
                    self.state["local"] |= stale
                    dump_yaml(self.root / "compose.yml", {"services": services})
                    done = self.run_script("--chdir", str(self.root))
                    self.assertEqual(done.returncode, 1, done.stderr)

    def test_an_image_for_another_platform_is_named_in_the_log(self) -> None:
        self.state["registries"] = published(UPSTREAM, S390X)
        for _ in ("first deploy", "second deploy"):
            log = self.assert_deployed(UPSTREAM)
            self.assertIn(f"{MIRRORED} lacks linux/amd64", log)

    def test_a_node_that_has_not_reported_yet_adds_no_platform(self) -> None:
        self.state["nodes"]["joining"] = {}
        self.assertIn("joining", self.assert_deployed(UPSTREAM))
        self.assertEqual(self.held(MIRRORED), AMD64)
        self.assertEqual(self.buildx_calls(), [])

    def test_a_cluster_that_reports_no_platform_fails_the_deploy(self) -> None:
        self.state["nodes"] = {"manager": {}}
        self.assertEqual(self.deploy(UPSTREAM).returncode, 1)
        self.assertEqual(self.upstream_requests(), [])

    def test_a_built_image_is_pushed_and_never_looked_up_upstream(self) -> None:
        services = {
            "shop": {"build": {"context": "."}, "image": BUILT},
            "worker": {"image": BUILT},
        }
        dump_yaml(self.root / "compose.yml", {"services": services})
        done = self.run_script("--chdir", str(self.root))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.held(f"{REGISTRY}/{BUILT}"), AMD64)
        self.assertEqual(self.upstream_requests(), [])


class TestAMixedCluster(RegistryCase):
    def setUp(self) -> None:
        super().setUp()
        self.state["nodes"]["worker"] = ARM

    def test_a_new_tag_arrives_with_exactly_the_platforms_of_the_nodes(self) -> None:
        self.assert_deployed(UPSTREAM)
        self.assertEqual(self.held(MIRRORED), BOTH)

    def test_a_node_that_joins_later_is_served_by_the_next_deploy(self) -> None:
        self.state["nodes"]["worker"] = X86
        self.assert_deployed(UPSTREAM)
        self.assertEqual(self.held(MIRRORED), AMD64)
        self.state["nodes"]["late"] = ARM
        self.assert_deployed(MIRRORED)
        self.assertEqual(self.held(MIRRORED), BOTH)

    def test_the_next_deploy_repairs_what_lacks_a_platform(self) -> None:
        for held in (AMD64, ARM64, {"manifests": [AMD64, S390X]}):
            with self.subTest(held=held):
                self.hold(MIRRORED, held)
                self.assert_deployed(MIRRORED)
                self.assertEqual(self.held(MIRRORED), BOTH)

    def test_a_repair_drops_no_platform_the_upstream_gave_up(self) -> None:
        self.state["registries"] = published(UPSTREAM, {"manifests": [AMD64]})
        self.hold(MIRRORED, ARM64)
        self.assertIn(f"{MIRRORED} lacks linux/amd64", self.assert_deployed(MIRRORED))
        self.assertEqual(self.held(MIRRORED), ARM64)

    def test_a_complete_tag_asks_no_upstream(self) -> None:
        self.assert_deployed(UPSTREAM)
        self.assert_deployed(MIRRORED)
        self.assertEqual(self.upstream_requests(), [])
        self.assertEqual(self.buildx_calls(), [])

    def test_an_image_without_a_needed_platform_does_not_stop_the_deploy(self) -> None:
        for offered, arrives in (
            ({"manifests": [AMD64, S390X]}, {"manifests": [AMD64]}),
            (AMD64, AMD64),
            (S390X, S390X),
        ):
            with self.subTest(offered=offered):
                self.state["registries"] = published(UPSTREAM, offered)
                first = self.assert_deployed(UPSTREAM)
                self.assertEqual(self.held(MIRRORED), arrives)
                second = self.assert_deployed(MIRRORED)
                self.assertEqual(self.copies(), [])
                for log in (first, second):
                    self.assertIn(f"{MIRRORED} lacks linux/arm64", log)

    def test_an_index_for_no_node_at_all_fails_the_deploy(self) -> None:
        self.state["registries"] = published(UPSTREAM, {"manifests": [S390X]})
        done = self.deploy(UPSTREAM)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertNotIn(MIRRORED, self.state["registries"])

    def test_the_copy_stays_while_the_upstream_fails(self) -> None:
        for away, failing in (
            (True, ""),
            (False, "buildx imagetools create"),
            (False, "buildx "),
        ):
            with self.subTest(away=away, failing=failing):
                self.hold(MIRRORED, AMD64)
                self.state |= {"upstream_away": away, "failing": failing}
                self.assertIn(f"keep {MIRRORED}", self.assert_deployed(MIRRORED))
                self.assertEqual(self.held(MIRRORED), AMD64)

    def test_a_missing_tag_fails_the_deploy_while_the_upstream_is_away(self) -> None:
        self.state["upstream_away"] = True
        done = self.deploy(MIRRORED)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn(UPSTREAM, done.stderr)

    def test_the_copy_takes_the_route_of_the_daemon(self) -> None:
        proxies = {
            "http": "http://proxy.example:3128",
            "https": "http://proxy.example:3129",
            "no": "manager.example",
        }
        self.state["route"] = {"mirrors": ["http://cache.example:5001/"], **proxies}
        self.assert_deployed(UPSTREAM)
        registries = {
            REGISTRY: {"http": True},
            "cache.example:5001": {"http": True},
            "docker.io": {"mirrors": ["cache.example:5001"]},
        }
        self.assertEqual(
            self.state["route_taken"], {"registries": registries, **proxies}
        )

    def test_a_hidden_proxy_login_can_be_set_for_the_deploy(self) -> None:
        self.state["route"]["https"] = "http://xxxxx:xxxxx@proxy.example:3128"
        warning = "docker info hides the login of the proxy; set HTTPS_PROXY"
        self.assertIn(warning, self.assert_deployed(UPSTREAM))
        del self.state["registries"][MIRRORED]
        self.proxies = {"HTTPS_PROXY": "http://proxy.example:3128"}
        self.assertNotIn(warning, self.assert_deployed(UPSTREAM))
        taken = self.state["route_taken"]["https"]
        self.assertEqual(taken, self.proxies["HTTPS_PROXY"])


class TestAnImagePinnedByDigest(RegistryCase):
    def setUp(self) -> None:
        super().setUp()
        self.pinned = f"nginx@{digest_of(OFFERED)}"

    def test_it_stays_reachable_under_its_digest(self) -> None:
        for worker in (X86, ARM):
            with self.subTest(worker=worker):
                self.state["nodes"]["worker"] = worker
                self.state["registries"] = published(UPSTREAM, OFFERED)
                self.assert_deployed(self.pinned)
                self.assertEqual(self.held(f"{REGISTRY}/{self.pinned}"), OFFERED)
                self.assert_deployed(f"{REGISTRY}/{self.pinned}")
                self.assertEqual(self.upstream_requests(), [])

    def test_a_digest_of_one_platform_is_named_in_the_log(self) -> None:
        self.state["nodes"]["worker"] = ARM
        pinned = f"nginx@{digest_of(AMD64)}"
        self.state["registries"] = published(pinned, AMD64)
        for _ in ("first deploy", "second deploy"):
            log = self.assert_deployed(pinned)
            self.assertIn(f"{REGISTRY}/{pinned} lacks linux/arm64", log)
        self.assertEqual(self.upstream_requests(), [])

    def test_a_copy_under_another_digest_fails_the_deploy(self) -> None:
        self.state["referrers"] = True
        done = self.deploy(self.pinned)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn(f"{REGISTRY}/{self.pinned}", done.stderr)


class TestAnImageOutsideEveryStack(RegistryCase):
    def seed(self, *flags: str) -> None:
        done = self.run_script("--image", MIRRORED, *flags)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_it_is_mirrored_like_the_image_of_a_stack(self) -> None:
        for worker, arrives in ((X86, AMD64), (ARM, BOTH)):
            with self.subTest(worker=worker):
                self.state["nodes"]["worker"] = worker
                self.state["registries"] = published(UPSTREAM, OFFERED)
                self.seed()
                self.assertEqual(self.held(MIRRORED), arrives)
                self.seed()
                self.assertEqual(self.upstream_requests(), [])

    def test_only_a_followed_tag_moves_with_the_upstream(self) -> None:
        new_amd64, new_arm64 = entry("linux/amd64", "-2"), entry("linux/arm64/v8", "-2")
        both = {"manifests": [new_amd64, new_arm64]}
        moved = {"manifests": [new_amd64, AMD64_V3, new_arm64]}
        for worker, before, after in ((X86, AMD64, new_amd64), (ARM, BOTH, both)):
            with self.subTest(worker=worker):
                self.state["nodes"]["worker"] = worker
                self.state["registries"] = published(UPSTREAM, moved)
                self.hold(MIRRORED, before)
                self.seed()
                self.assertEqual(self.held(MIRRORED), before)
                self.seed("--follow-tag")
                self.assertEqual(self.held(MIRRORED), after)
                self.seed("--follow-tag")
                self.assertEqual(self.copies(), [])

    def test_a_followed_tag_stays_while_the_upstream_is_away(self) -> None:
        for worker, held in ((X86, AMD64), (ARM, BOTH)):
            with self.subTest(worker=worker):
                self.state["nodes"]["worker"] = worker
                self.state["upstream_away"] = True
                self.hold(MIRRORED, held)
                self.seed("--follow-tag")
                self.assertEqual(self.held(MIRRORED), held)

    def test_an_image_without_the_registry_prefix_is_refused(self) -> None:
        done = self.run_script("--image", UPSTREAM)
        self.assertEqual(done.returncode, 1, done.stderr)
        self.assertIn("lacks the registry prefix", done.stderr)
        self.assertEqual(self.calls, [])


if __name__ == "__main__":
    unittest.main()
