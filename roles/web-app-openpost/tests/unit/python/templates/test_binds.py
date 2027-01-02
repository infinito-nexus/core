# covers: roles/web-app-openpost/templates/** roles/web-app-openpost/meta/services.yml plugins/lookup/bind_any.py tests/utils/templating.py
"""OpenPost's relay and provider listen on every family of the role network."""

from __future__ import annotations

import json
import re
import unittest
from types import SimpleNamespace

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import Environment, StrictUndefined, select_autoescape

from tests.utils.templating import as_lookup, bind_any
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "web-app-openpost"
SERVICES = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
RELAY_PORTS = SERVICES["relay"]["ports"]["internal"]
PROVIDER_PORTS = {"http": 8080, "https": 443}


def _render(template: str, dual: bool) -> str:
    """Args:
        template: the template's file name.
        dual: whether the role network is dual-stack.

    Returns:
        The rendered template.
    """
    lookups = {
        "bind_any": bind_any(dual),
        "config": lambda _application_id, path: [RELAY_PORTS[path.split(".")[-1]]],
        "volume": lambda _application_id, key: [SimpleNamespace(target=f"/{key}")],
    }
    environment = Environment(
        autoescape=select_autoescape(default_for_string=False),
        keep_trailing_newline=True,
        lstrip_blocks=True,
        trim_blocks=True,
        undefined=StrictUndefined,
    )
    environment.filters.update(CoreFilters().filters())
    environment.globals["lookup"] = lambda name, *terms, **options: as_lookup(
        lookups[name](*terms, **options)
    )
    environment.globals["query"] = lambda name, *terms, **options: lookups[name](
        *terms, **options
    )
    return environment.from_string(
        read_text(str(ROLE / "templates" / template))
    ).render(
        application_id="web-app-openpost",
        OPENPOST_LINKEDIN_CALLBACK="https://publish.example/cb",
        OPENPOST_PROVIDER=SimpleNamespace(
            ports=SimpleNamespace(internal=SimpleNamespace(**PROVIDER_PORTS))
        ),
        OPENPOST_PROVIDER_CREDENTIALS={
            "linkedin": {"client_id": "id", "client_secret": "s"}
        },
        OPENPOST_RELAY_CONNECT_TIMEOUT="5s",
        OPENPOST_RELAY_DOMAINS=["publish.example"],
        OPENPOST_RELAY_UPSTREAM_HOST="proxy",
        OPENPOST_RELAY_UPSTREAM_HTTP_PORT=80,
        OPENPOST_RELAY_UPSTREAM_PORT=443,
    )


class TestRelay(unittest.TestCase):
    def _listens(self, dual: bool) -> list[str]:
        return re.findall(
            r"^        listen (\S+);$", _render("relay.conf.j2", dual), re.MULTILINE
        )

    def test_an_ipv4_network_keeps_one_listener_per_port(self) -> None:
        self.assertEqual(
            self._listens(dual=False),
            [str(RELAY_PORTS["https"]), str(RELAY_PORTS["http"])],
        )

    def test_a_dual_stack_network_adds_the_ipv6_listeners(self) -> None:
        self.assertEqual(
            self._listens(dual=True),
            [
                str(RELAY_PORTS["https"]),
                f"[::]:{RELAY_PORTS['https']}",
                str(RELAY_PORTS["http"]),
                f"[::]:{RELAY_PORTS['http']}",
            ],
        )


class TestProvider(unittest.TestCase):
    def test_an_ipv4_network_names_no_address(self) -> None:
        self.assertNotIn("host", json.loads(_render("provider.json.j2", dual=False)))

    def test_a_dual_stack_network_adds_only_the_ipv6_address(self) -> None:
        ipv4 = json.loads(_render("provider.json.j2", dual=False))
        dual = json.loads(_render("provider.json.j2", dual=True))
        self.assertEqual(dual, {**ipv4, "host": "::"})


if __name__ == "__main__":
    unittest.main()
