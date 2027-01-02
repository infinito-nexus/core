# covers: roles/svc-registry-docker/** plugins/lookup/container_ports.py
from __future__ import annotations

import json
import unittest

from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

TEMPLATE = PROJECT_ROOT / "roles" / "svc-registry-docker" / ROLE_FILE_TEMPL_COMPOSE
BIND_HOST = "127.0.0.1"
INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:\n\n",
    "roles/sys-svc-container/templates/base.yml.j2": "    base: true\n\n",
}


def _registry(swarm: bool) -> dict:
    """Args:
        swarm: whether the deployment runs in swarm mode.

    Returns:
        The registry service, each lookup rendered as its name and terms.
    """
    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        loader=DictLoader(INCLUDES),
        lstrip_blocks=True,
        trim_blocks=True,
        undefined=StrictUndefined,
    )
    environment.globals["lookup"] = lambda name, *terms: f"{name}: {json.dumps(terms)}"
    rendered = environment.from_string(read_text(str(TEMPLATE))).render(
        entity_name="docker",
        DOCKER_BIND_HOST=BIND_HOST,
        IS_SWARM_MODE=swarm,
        REGISTRY_CONTAINER="docker-registry",
        REGISTRY_IMAGE="registry",
        REGISTRY_VERSION="3",
    )
    return load_yaml_str(rendered)["services"]["docker"]


class TestRegistryBind(unittest.TestCase):
    def test_compose_publishes_the_registry_on_the_docker_bind_host(self) -> None:
        self.assertEqual(
            _registry(swarm=False)["container_ports"],
            [["docker", "registry", BIND_HOST]],
        )

    def test_swarm_publishes_no_port(self) -> None:
        registry = _registry(swarm=True)
        self.assertNotIn("container_ports", registry)
        self.assertEqual(registry["networks"], {"hostnet": {}})


if __name__ == "__main__":
    unittest.main()
