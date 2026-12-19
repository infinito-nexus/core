import unittest
from pathlib import Path
from typing import ClassVar

from ansible.plugins.filter.core import to_bool
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.lookup.bind_any import LookupModule as BindAny
from utils.cache.files import PROJECT_ROOT, read_text

_TEMPLATE = (
    Path(PROJECT_ROOT)
    / "roles"
    / "svc-db-openldap"
    / "templates"
    / "nginx.stream.conf.j2"
)
_PORTS = {
    "services.openldap.ports.public.ldaps": 636,
    "services.openldap.ports.local.ldap": 8389,
}


def _lookup(name: str, *terms, **options):
    if name == "bind_any":
        return BindAny().run(list(terms), variables={}, **options)[0]
    application_id, path = terms
    assert (name, application_id) == ("config", "svc-db-openldap")
    return _PORTS[path]


class TestLdapsStream(unittest.TestCase):
    env: ClassVar[Environment]

    @classmethod
    def setUpClass(cls):
        cls.env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(),
            loader=DictLoader(
                {
                    "stream": read_text(str(_TEMPLATE)),
                    "roles/sys-front-tls/templates/ssl_credentials.j2": "",
                }
            ),
        )
        cls.env.filters["bool"] = to_bool
        cls.env.globals["lookup"] = _lookup

    def _listen_lines(self, ipv6_active: bool) -> list[str]:
        rendered = self.env.get_template("stream").render(
            NETWORK_IPV6_ACTIVE=ipv6_active
        )
        return [
            line.strip()
            for line in rendered.splitlines()
            if line.strip().startswith("listen")
        ]

    def test_legacy_listens_on_ipv4_only_with_a_space_before_ssl(self):
        self.assertEqual(self._listen_lines(False), ["listen 636 ssl;"])

    def test_standard_adds_the_ipv6_twin(self):
        self.assertEqual(
            self._listen_lines(True), ["listen 636 ssl;", "listen [::]:636 ssl;"]
        )


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
