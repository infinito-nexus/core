# covers: roles/web-app-nod/templates/nginx/** roles/web-app-nod/tests/unit/*/** utils/** templates/**
"""What the front proxy adds behind the sign-in gate of Nod."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace

from ansible.plugins.filter.core import to_bool
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text

TEMPLATES = PROJECT_ROOT / "roles/web-app-nod/templates/nginx"
OWNER_CONF = "roles/web-app-nod/templates/nginx/owner.conf.j2"
LOCATION = "roles/sys-svc-proxy/templates/location/html.conf.j2"
TOKEN = "t" * 48
HSTS = "max-age=31536000"


def render(name: str, owner: str, tls: bool) -> str:
    """Render one nginx snippet with a stand-in for the shared location.

    Args:
        name: file name below ``templates/nginx``.
        owner: account name of the one person Nod serves.
        tls: whether the platform serves HTTPS.

    Returns:
        The rendered snippet.
    """
    env = Environment(
        autoescape=select_autoescape(default_for_string=False),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        loader=DictLoader(
            {
                OWNER_CONF: read_text(str(PROJECT_ROOT / OWNER_CONF)),
                LOCATION: (
                    "location {{ location }} "
                    "{{ 'gated' if sso_proxy_enabled else 'open' }} {\n"
                    "{{ webserver_location_extra_configuration }}\n"
                    "}\n"
                ),
            }
        ),
    )
    env.filters["bool"] = to_bool
    env.filters["to_json"] = json.dumps
    env.filters["security_headers"] = lambda *_terms: SimpleNamespace(hsts=HSTS)
    answers = {"tls": tls, "sso": True, "applications": {}}
    env.globals["lookup"] = lambda plugin, *_terms: answers[plugin]
    return env.from_string(read_text(str(TEMPLATES / name))).render(
        application_id="web-app-nod",
        domain="nod.example.test",
        NOD_ACCESS_TOKEN=TOKEN,
        NOD_OWNER_USERNAME=owner,
        WEBSERVER_SECURITY_HEADERS={},
    )


class TestApiLocation(unittest.TestCase):
    def test_the_api_stands_behind_the_same_gate(self) -> None:
        text = render("api.conf.j2", "biber", tls=True)
        self.assertTrue(text.lstrip().startswith("location /api/ gated {"), text)
        self.assertIn(render("owner.conf.j2", "biber", tls=True).strip(), text)

    def test_the_api_keeps_https_pinned_only_where_https_exists(self) -> None:
        for tls in (True, False):
            with self.subTest(tls=tls):
                self.assertEqual(HSTS in render("api.conf.j2", "biber", tls), tls)


if __name__ == "__main__":
    unittest.main()
