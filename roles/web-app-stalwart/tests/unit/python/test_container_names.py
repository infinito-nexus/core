"""container_address answers with services.<key>.name, which must be the name compose gives."""

from __future__ import annotations

import unittest

from jinja2 import Environment, FunctionLoader, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import ROLE_FILE_META_SERVICES, ROLE_FILE_TEMPL_COMPOSE

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-stalwart"


class TestContainerNames(unittest.TestCase):
    def test_every_service_names_the_container_compose_creates(self) -> None:
        services = load_yaml_any(ROLE / ROLE_FILE_META_SERVICES)

        def lookup(kind: str, *terms, **_options) -> str:
            if kind == "config":
                _services, service, field = terms[1].split(".")
                return services[service][field]
            return f"{terms[0]}: {terms[1]}" if kind == "compose_only" else ""

        env = Environment(
            loader=FunctionLoader(lambda _include: ""),
            autoescape=select_autoescape(default_for_string=False),
        )
        env.filters["bool"] = bool
        rendered = env.from_string(read_text(ROLE / ROLE_FILE_TEMPL_COMPOSE)).render(
            lookup=lookup,
            STALWART_CONTAINER=services["stalwart"]["name"],
            STALWART_ACTIVE_PROVIDER=True,
            STALWART_ANTIVIRUS_ENABLED=True,
        )
        created = {
            key: block["container_name"]
            for key, block in load_yaml_str(rendered).items()
        }
        self.assertEqual(set(created), {"stalwart", "webmail", "clamav"})
        self.assertEqual(created, {key: services[key]["name"] for key in created})


if __name__ == "__main__":
    unittest.main()
