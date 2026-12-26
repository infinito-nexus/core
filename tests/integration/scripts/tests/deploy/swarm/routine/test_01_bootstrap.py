"""01_bootstrap.sh layers the shared cache overrides onto the lab nodes only when their variables are set."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

BOOTSTRAP = (
    PROJECT_ROOT
    / "scripts"
    / "tests"
    / "deploy"
    / "swarm"
    / "routine"
    / "01_bootstrap.sh"
)
SHARED = "INFINITO_CACHE_SHARED_HOST_PATH"
HOST_PACMAN = "INFINITO_CACHE_HOST_PACMAN_PATH"
BASE = "compose/swarm/compose.yml"
CACHE = "compose/swarm/cache.override.yml"
SHARED_CACHE = "compose/swarm/shared-cache.override.yml"
PACMAN = "compose/swarm/pacman.override.yml"
IPV6 = "compose/swarm/ipv6.override.yml"
FIXTURES = Path(__file__).parent / "fixtures"
DOCKER_STUB = FIXTURES / "bootstrap_docker.sh"
NOOP_STUB = FIXTURES / "noop.sh"
PYTHON_STUB = FIXTURES / "python3.sh"
DELEGATING_PYTHON_STUB = FIXTURES / "python3_delegating.sh"
TOPOLOGY_STUB = FIXTURES / "topology.sh"


def bootstrap(
    frontend: bool, cache_env: dict[str, str], python: Path = PYTHON_STUB
) -> dict[str, list[str]]:
    """Run 01_bootstrap.sh against stubs and return the compose files per call.

    Args:
        frontend: whether a package-cache frontend runs on the host.
        cache_env: the variables the run exports beyond or in place of the
            fixed ones; a key left out is missing from the environment.
        python: the ``python3`` the script calls.

    Returns:
        The ``-f`` files of the ``build`` and the ``up`` compose call, relative
        to the checkout.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / "repo"
        swarm = root / "scripts" / "tests" / "deploy" / "swarm"
        (swarm / "routine").mkdir(parents=True)
        (swarm / "routine" / "01_bootstrap.sh").symlink_to(BOOTSTRAP)
        bin_dir = Path(tmp) / "bin"
        loader = root / "scripts" / "meta" / "env" / "load.sh"
        loader.parent.mkdir(parents=True)
        loader.write_text("")
        links = {
            swarm / "utils" / "topology" / "base.sh": TOPOLOGY_STUB,
            swarm / "utils" / "unmount" / "nfs_mounts.sh": NOOP_STUB,
            swarm / "utils" / "unmount" / "host_state.sh": NOOP_STUB,
            bin_dir / "docker": DOCKER_STUB,
            bin_dir / "python3": python,
            **{
                bin_dir / name: NOOP_STUB
                for name in ("apt-get", "sudo", "ansible-playbook", "make")
            },
        }
        for path, fixture in links.items():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.symlink_to(fixture)
        log = Path(tmp) / "calls.log"
        log.touch()
        env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith("INFINITO_") and k != "BASH_ENV"
        }
        env.update(
            PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            STUB_LOG=str(log),
            STUB_FRONTEND="up" if frontend else "down",
            RUNNER_TEMP=tmp,
            APP_ID="web-app-demo",
            INFINITO_DOMAIN="infinito.example",
            INFINITO_CONTAINER="own",
            INFINITO_DIR_VAR_LIB="/var/lib/infinito",
            INFINITO_IMAGE="infinito-arch:latest",
            INFINITO_INSTANCE="0",
            INFINITO_IP_FLAVOR="legacy",
            INFINITO_CACHE_REGISTRY_CA_HOST_PATH="/srv/registry-ca",
        )
        env.update(cache_env)
        done = subprocess.run(
            ["bash", str(swarm / "routine" / "01_bootstrap.sh")],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        if done.returncode != 0:
            raise AssertionError(f"bootstrap failed: {done.stderr}")
        calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
        out: dict[str, list[str]] = {}
        for call in calls:
            words = call.split()
            if words[:2] != ["docker", "compose"]:
                continue
            step = "build" if "build" in words else "up"
            out[step] = [
                os.path.relpath(os.path.normpath(words[i + 1]), root)
                for i, word in enumerate(words)
                if word == "-f"
            ]
        return out


class TestSwarmSharedCacheLayering(unittest.TestCase):
    def test_a_shared_folder_is_layered_onto_the_nodes(self) -> None:
        calls = bootstrap(True, {SHARED: "/srv/shared", HOST_PACMAN: ""})
        self.assertEqual(calls["build"], [BASE, CACHE, SHARED_CACHE])

    def test_a_host_pacman_cache_adds_its_read_only_layer(self) -> None:
        calls = bootstrap(True, {SHARED: "/srv/shared", HOST_PACMAN: "/srv/pkg"})
        self.assertEqual(calls["build"], [BASE, CACHE, SHARED_CACHE, PACMAN])

    def test_a_host_pacman_cache_needs_the_shared_folder(self) -> None:
        calls = bootstrap(True, {SHARED: "", HOST_PACMAN: "/srv/pkg"})
        self.assertEqual(calls["build"], [BASE, CACHE])

    def test_an_env_without_the_cache_keys_layers_neither(self) -> None:
        calls = bootstrap(True, {})
        self.assertEqual(calls["build"], [BASE, CACHE])

    def test_without_a_cache_stack_no_cache_override_is_layered(self) -> None:
        calls = bootstrap(False, {SHARED: "/srv/shared", HOST_PACMAN: "/srv/pkg"})
        self.assertEqual(calls["build"], [BASE])

    def test_the_nodes_start_with_the_files_they_were_built_with(self) -> None:
        calls = bootstrap(True, {SHARED: "/srv/shared", HOST_PACMAN: "/srv/pkg"})
        self.assertEqual(calls["up"], calls["build"])


class TestGithubRowWithoutCacheStack(unittest.TestCase):
    def test_a_cache_base_nobody_may_create_leaves_the_bring_up_alone(self) -> None:
        absent = Path("/proc") / f"infinito-absent-{os.getpid()}"
        calls = bootstrap(
            False,
            {
                "GITHUB_ACTIONS": "true",
                "INFINITO_CACHE_STACK": "false",
                "INFINITO_INFRA_CACHE_DIR": str(absent),
                "STUB_REPO": str(PROJECT_ROOT),
                "STUB_PYTHON": sys.executable,
            },
            DELEGATING_PYTHON_STUB,
        )
        self.assertEqual([calls["up"], absent.exists()], [[BASE], False])


class TestIpFlavorLayering(unittest.TestCase):
    def test_the_standard_flavor_layers_the_ipv6_lab_network_onto_the_base(
        self,
    ) -> None:
        calls = bootstrap(
            True,
            {
                "INFINITO_IP_FLAVOR": "standard",
                "INFINITO_SWARM_LAB_SUBNET": "192.168.201.0/24",
                "INFINITO_SWARM_LAB_SUBNET6": "fd42:0:0:6::/64",
            },
        )
        self.assertEqual([calls["build"], calls["up"]], [[BASE, IPV6, CACHE]] * 2)

    def test_an_unknown_flavor_stops_the_bring_up(self) -> None:
        with self.assertRaisesRegex(AssertionError, "must be legacy or standard"):
            bootstrap(False, {"INFINITO_IP_FLAVOR": "dual"})


if __name__ == "__main__":
    unittest.main()
