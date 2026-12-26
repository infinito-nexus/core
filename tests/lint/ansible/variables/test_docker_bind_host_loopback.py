from __future__ import annotations

import ipaddress
import re
import shutil
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils import infra_inventory
from utils.cache.files import iter_project_files, read_text
from utils.cache.yaml import load_yaml, load_yaml_tagged
from utils.env.handlers.infinito.cache.paths import BASE_KEY
from utils.env.handlers.infinito.tools.models import KEY as MODELS_KEY
from utils.inventory import tools_vars

from . import PROJECT_ROOT
from .test_play_environment_sources_not_overridden import _target_files, scan

GENERAL_VARS = PROJECT_ROOT / "group_vars" / "all" / "00_general.yml"
NAME = "DOCKER_BIND_HOST"
KEY = re.compile(rf"^\s*{NAME}\s*:", re.MULTILINE)
RENDERED_INVENTORIES = frozenset(
    {tools_vars.RENDERED.as_posix(), infra_inventory.INVENTORY_RENDERED.as_posix()}
)
NESTED_DOCKER_INVENTORIES = RENDERED_INVENTORIES | {
    tools_vars.TEMPLATE.as_posix(),
    infra_inventory.INVENTORY_TEMPLATE.as_posix(),
}


def _render(docker_in_container: bool) -> str:
    environment = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
    environment.filters["bool"] = lambda value: (
        value is True or str(value).lower() == "true"
    )
    source = load_yaml(GENERAL_VARS)[NAME]
    return environment.from_string(source).render(
        DOCKER_IN_CONTAINER=docker_in_container
    )


def _rendered_bind_hosts() -> dict[str, object]:
    """Render both nested Docker inventory templates through their renderers.

    Returns:
        The ``DOCKER_BIND_HOST`` of each rendered inventory, keyed by its path
        relative to the repository root.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for template in (tools_vars.TEMPLATE, infra_inventory.INVENTORY_TEMPLATE):
            (root / template).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(PROJECT_ROOT / template, root / template)
        rendered = (
            tools_vars.render(
                root, [], {BASE_KEY: "/c/cache", MODELS_KEY: "/c/models"}
            ),
            infra_inventory.render_inventory(
                root,
                {
                    **{
                        key: f"/c/{name}"
                        for name, key in infra_inventory.INVENTORY_KEYS.items()
                    },
                    infra_inventory.REGISTRIES_KEY: "ghcr.io",
                },
            ),
        )
        return {
            path.relative_to(root).as_posix(): load_yaml(path).get(NAME)
            for path in rendered
        }


class TestDockerBindHostLoopback(unittest.TestCase):
    def test_the_host_binds_loopback(self) -> None:
        rendered = _render(False)
        self.assertTrue(
            ipaddress.ip_address(rendered).is_loopback,
            f"{NAME} renders {rendered!r} outside nested Docker, which publishes "
            "every backend port beyond the host",
        )

    def test_only_nested_docker_binds_wider(self) -> None:
        self.assertFalse(ipaddress.ip_address(_render(True)).is_loopback)

    def test_no_file_overrides_the_bind_host(self) -> None:
        offenders: list[str] = []
        for relative in _target_files():
            offenders.extend(
                scan(
                    relative,
                    load_yaml_tagged(PROJECT_ROOT / relative),
                    frozenset({NAME}),
                )
            )
        self.assertEqual(
            offenders,
            [],
            f"{NAME} is defined once in {GENERAL_VARS.relative_to(PROJECT_ROOT)}; "
            "an override can widen it past loopback:\n" + "\n".join(offenders),
        )

    def test_only_the_general_vars_and_nested_docker_inventories_set_it(self) -> None:
        root = f"{PROJECT_ROOT}/"
        allowed = NESTED_DOCKER_INVENTORIES | {
            str(GENERAL_VARS.relative_to(PROJECT_ROOT))
        }
        offenders = [
            relative
            for absolute in iter_project_files(extensions=(".yml", ".yaml", ".j2"))
            if (relative := absolute.removeprefix(root)) not in allowed
            and KEY.search(read_text(absolute))
        ]
        self.assertEqual(
            offenders,
            [],
            f"{NAME} is set as a key outside {sorted(allowed)}, which can widen "
            "it past loopback from group_vars, host_vars or role variables",
        )

    def test_the_nested_docker_inventories_bind_beyond_loopback(self) -> None:
        hosts = _rendered_bind_hosts()
        self.assertEqual(set(hosts), RENDERED_INVENTORIES)
        for relative, host in hosts.items():
            with self.subTest(path=relative):
                self.assertFalse(ipaddress.ip_address(host).is_loopback)


if __name__ == "__main__":
    unittest.main()
