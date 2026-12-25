# covers: scripts/tests/deploy/utils/compat.sh
# covers: plugins/lookup/compose_networks.py
from __future__ import annotations

import importlib.util
import subprocess
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_str
from utils.github.variant.baseline import BASELINE_FLOOR
from utils.networks.render import BRIDGE_MTU_OPTION

from ._migration_helpers import COMPAT, checkout_fixups, placed, reread, stages_here

NETWORKS = Path("plugins/lookup/compose_networks.py")
BRIDGE = "networks:\n  default:\n    name: openbao\n    driver: bridge\n"
OVERLAY = "networks:\n  default:\n    name: openbao\n    driver: overlay\n"


def _released(ref: str) -> str | None:
    """Args:
        ref: the release tag to read from.

    Returns:
        The network lookup at that release, or None when the tag is not fetched.
    """
    shown = subprocess.run(
        ["git", "show", f"{ref}:{NETWORKS.as_posix()}"],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return shown.stdout if shown.returncode == 0 else None


def _fixed(text: str) -> str:
    with tempfile.TemporaryDirectory() as raw:
        root = Path(raw)
        stages_here(root)
        target = placed(root, NETWORKS, text)
        result = checkout_fixups(root, COMPAT)
        if result.returncode:
            raise AssertionError(result.stderr)
        return reread(target)


def _default_network(source: str, rendered: str, mtu: int | None) -> dict:
    """Args:
        source: the network lookup to run.
        rendered: the block its renderer returns.
        mtu: the MTU of the nested daemon, None on a bare host.

    Returns:
        The default network of the block the lookup hands to the compose file.
    """
    with tempfile.TemporaryDirectory() as raw:
        path = placed(Path(raw), NETWORKS, source)
        spec = importlib.util.spec_from_file_location("baseline_networks", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    variables = {"application_id": "web-app-openbao"}
    if mtu is not None:
        variables["SYS_DOCKER_DAEMONM_MTU"] = mtu
    context = SimpleNamespace(
        vars=variables,
        templar=None,
        deployment_mode="compose",
        registry={},
        lookup_config=None,
        lookup_database=None,
    )
    with unittest.mock.patch.multiple(
        module,
        build_context=unittest.mock.Mock(return_value=context),
        resolve_var=lambda _templar, value: value,
        render_compose_networks=unittest.mock.Mock(return_value=rendered),
    ):
        block = module.LookupModule().run([], variables)[0]
    return load_yaml_str(block)["networks"]["default"]


class TestBaselineBridgeMtu(unittest.TestCase):
    def _baseline(self, ref: str) -> str:
        text = _released(ref)
        if text is None:
            self.skipTest(f"{ref} is not fetched")
        return text

    def test_the_baseline_network_carries_the_nested_daemons_mtu(self) -> None:
        for ref in (BASELINE_FLOOR, "v17.0.0"):
            released = self._baseline(ref)
            with self.subTest(ref=ref):
                self.assertNotIn(
                    "driver_opts", _default_network(released, BRIDGE, 1450)
                )
                self.assertEqual(
                    _default_network(_fixed(released), BRIDGE, 1450)["driver_opts"],
                    {BRIDGE_MTU_OPTION: "1450"},
                )

    def test_a_bare_host_and_an_overlay_stay_as_released(self) -> None:
        fixed = _fixed(self._baseline("v17.0.0"))
        for rendered, mtu in ((BRIDGE, None), (OVERLAY, 1450)):
            with self.subTest(rendered=rendered, mtu=mtu):
                self.assertNotIn("driver_opts", _default_network(fixed, rendered, mtu))

    def test_a_baseline_that_writes_the_mtu_stays_as_released(self) -> None:
        text = "bridge_mtu = None\n"
        self.assertEqual(_fixed(text), text)


if __name__ == "__main__":
    unittest.main()
