# covers: roles/svc-dns-unbound/** tests/unit/*/roles/svc-dns-unbound/** utils/** group_vars/** plugins/** library/** templates/** roles/web-app-mailu/vars/main.yml
from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_str
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLES = PROJECT_ROOT / "roles"
RESOLVER = ("config", "svc-dns-unbound", "networks.local.dns_resolver")
RESOLVER_ADDRESS = "192.0.2.53"


class TestNoHostPort(unittest.TestCase):
    def test_mailu_reaches_the_resolver_on_its_network(self):
        mailu = load_yaml_str(
            read_text(str(ROLES / "web-app-mailu" / ROLE_FILE_VARS_MAIN))
        )
        asked = []
        rendered = (
            Environment(
                undefined=StrictUndefined,
                autoescape=select_autoescape(default_for_string=False),
            )
            .from_string(mailu["MAILU_DNS_RESOLVER"])
            .render(lookup=lambda *terms: asked.append(terms) or RESOLVER_ADDRESS)
        )
        self.assertEqual(rendered, RESOLVER_ADDRESS)
        self.assertEqual(asked, [RESOLVER])


if __name__ == "__main__":
    unittest.main()
