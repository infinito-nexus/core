from __future__ import annotations

import re
import tempfile
import unittest
from pathlib import Path

from cli.administration.deploy.development.extra_mounts import write_mounts_override
from tests.utils.workflow_words import step_options
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.env.handlers.infinito.cache.paths import BASE_KEY
from utils.infra import NETWORK, ROOTS_OVERRIDE, SERVICE

_CACHE_KEY = re.compile(r"INFINITO_CACHE_[A-Z_]+")
_CACHE_INSPECT = re.compile(r"docker inspect[^\n]*(registry-cache|package-cache)")
_WORKSPACE = PROJECT_ROOT / ".github" / "workflows" / "call-test-workspace.yml"
_JOB = "test-workspace"
_BASE_MOUNT = f"${{{BASE_KEY}}}:${{{BASE_KEY}}}"
_PREPARE = ("-m", "cli.meta.cache.base")


def _worktree_cache_wiring(text: str) -> list[str]:
    """Args:
        text: content of a worktree script.

    Returns:
        Every cache key it pins and every cache container it inspects.
    """
    return [*_CACHE_KEY.findall(text), *_CACHE_INSPECT.findall(text)]


def _writable_checkout_binds(volumes: list, roots: list[Path]) -> list[str]:
    """Args:
        volumes: compose volume entries of the runner.
        roots: checkout roots the runner sees.

    Returns:
        Every bind of a checkout root that is not read-only.
    """
    found: list[str] = []
    for volume in volumes:
        if isinstance(volume, str):
            source, _, rest = volume.partition(":")
            writable = not rest.endswith(":ro")
        else:
            source = str(volume.get("source", ""))
            writable = not volume.get("read_only", False)
        if writable and any(Path(source).is_relative_to(root) for root in roots):
            found.append(source)
    return found


class TestWorktreeUpWritesNoCacheWiring(unittest.TestCase):
    def test_worktree_up_pins_no_cache_key_and_inspects_no_cache(self) -> None:
        for name in ("up.sh", "lib.sh"):
            text = read_text(str(PROJECT_ROOT / "scripts/system/worktree" / name))
            self.assertEqual(_worktree_cache_wiring(text), [], name)

    def test_a_planted_cache_pin_would_be_found(self) -> None:
        planted = "INFINITO_CACHE_NETWORK=x\ndocker inspect infinito-registry-cache\n"
        self.assertEqual(len(_worktree_cache_wiring(planted)), 2)


class TestCheckoutRootsStayReadOnly(unittest.TestCase):
    def setUp(self) -> None:
        self.roots = [Path("/srv/core"), Path("/home/me/.local/share/worktrees")]

    def _volumes(self) -> list:
        compose = load_yaml(PROJECT_ROOT / "compose/infra.yml")
        volumes = list(compose["services"][SERVICE]["volumes"])
        with tempfile.TemporaryDirectory() as tmp:
            relative = write_mounts_override(
                Path(tmp), self.roots, service=SERVICE, override=ROOTS_OVERRIDE
            )
            override = load_yaml(Path(tmp) / relative)
        return [*volumes, *override["services"][SERVICE]["volumes"]]

    def test_every_checkout_root_is_mounted_read_only(self) -> None:
        self.assertEqual(_writable_checkout_binds(self._volumes(), self.roots), [])

    def test_a_writable_checkout_bind_would_be_found(self) -> None:
        planted = [
            *self._volumes(),
            {"type": "bind", "source": "/srv/core", "target": "/srv/core"},
            "/home/me/.local/share/worktrees/x:/x",
        ]
        self.assertEqual(
            _writable_checkout_binds(planted, self.roots),
            ["/srv/core", "/home/me/.local/share/worktrees/x"],
        )

    def test_the_cache_names_resolve_to_the_runner_on_the_infra_network(self) -> None:
        compose = load_yaml(PROJECT_ROOT / "compose/infra.yml")
        joined = compose["services"][SERVICE]["networks"]
        (network,) = joined
        self.assertEqual(compose["networks"][network]["name"], NETWORK)

    def test_the_infra_network_carries_the_stack_network_mtu(self) -> None:
        mtu = "com.docker.network.driver.mtu"
        stack = load_yaml(PROJECT_ROOT / "compose.yml")["networks"]["default"]
        infra = load_yaml(PROJECT_ROOT / "compose/infra.yml")["networks"]
        (network,) = infra.values()
        self.assertEqual(network["driver_opts"][mtu], stack["driver_opts"][mtu])


class TestTheBaseIsPreparedBeforeTheDaemonBindsIt(unittest.TestCase):
    def test_the_workspace_job_prepares_the_base_before_mounting_it(self) -> None:
        steps = step_options(_WORKSPACE, _JOB)
        prepared = [index for index, options in enumerate(steps) if _PREPARE in options]
        mounted = [
            index
            for index, options in enumerate(steps)
            if ("-v", _BASE_MOUNT) in options
        ]
        self.assertTrue(prepared)
        self.assertTrue(mounted)
        self.assertLess(min(prepared), min(mounted))


if __name__ == "__main__":
    unittest.main()
