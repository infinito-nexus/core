# covers: roles/web-app-stalwart/meta/services.yml roles/web-app-stalwart/vars/main.yml
from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.lookup import image
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"
SWARM = {
    "DEPLOYMENT_MODE": "swarm",
    "swarm": {"registry": {"host": "manager.example", "port": 5000}},
}


class TestTheMigrationTool(unittest.TestCase):
    def test_a_swarm_pulls_it_from_the_registry_the_role_declares(self) -> None:
        services = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
        lookups = {
            "applications": lambda *_a, **_k: [{ROLE.name: {"services": services}}],
            "registry_vendors": lambda terms, **_k: terms,
        }

        def lookup(_name: str, *terms: str, **options: bool) -> str:
            return image.LookupModule().run(list(terms), variables=SWARM, **options)[0]

        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        expression = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))[
            "STALWART_MIGRATE_IMAGE"
        ]
        with patch.object(image, "lookup_loader") as loader:
            loader.get.side_effect = lambda name, **_k: Mock(run=lookups[name])
            rendered = env.from_string(expression).render(
                application_id=ROLE.name, lookup=lookup
            )
        tool = services["stalwart_migrate"]
        self.assertEqual(rendered, f"{tool['image']}:{tool['version']}")


if __name__ == "__main__":
    unittest.main()
