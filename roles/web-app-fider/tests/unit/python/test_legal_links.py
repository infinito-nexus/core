# covers: roles/web-app-fider/templates/env.j2 roles/web-app-fider/templates/nginx/legal_pages.conf.j2 roles/web-app-fider/meta/server.yml
from __future__ import annotations

import re
import unittest

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from plugins.filter.dotenv import FilterModule as DotenvFilters
from plugins.filter.legal_native import FilterModule as LegalNativeFilters
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVER, ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-fider"
SITE = "feedback.example.org"
PAGES = {
    "imprint": "https://html.example.org/legal/imprint.html",
    "privacy": "https://html.example.org/legal/privacy.html",
}
ANSWERS = {
    "tls": f"https://{SITE}",
    "domain": SITE,
    "database": "fider",
    "config": "jwt",
    "objstore": False,
    "email": {
        "from": "noreply@example.org",
        "host": "mail",
        "port": 25,
        "username": "",
        "password": "",
        "start_tls": "false",
    },
}


def _lookup(name: str, *terms: str) -> object:
    if name == "network_url":
        return terms[0].replace("https://html.example.org", "http://html.onion")
    if terms[1:] == ("services.fider.legal_pages",):
        return load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["fider"][
            "legal_pages"
        ]
    return ANSWERS[name]


def _render(template: str, legal: dict[str, str]) -> str:
    env = Environment(
        loader=DictLoader(
            {
                template: read_text(str(ROLE / "templates" / template)),
                "roles/sys-svc-container/templates/env.j2": "",
            }
        ),
        trim_blocks=True,
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(DotenvFilters().filters())
    env.filters.update(LegalNativeFilters().filters())
    env.filters["items2dict"] = CoreFilters().filters()["items2dict"]
    env.filters["bool"] = bool
    env.globals["lookup"] = _lookup
    return env.get_template(template).render(
        application_id=ROLE.name,
        domain=SITE,
        DEPLOYMENT_MODE="compose",
        service_provider={"legal": legal},
    )


def _legal_options(legal: dict[str, str]) -> dict[str, str]:
    lines = _render("env.j2", legal).splitlines()
    pairs = (line.split("=", 1) for line in lines if line.startswith("LEGAL_"))
    return {name: value.strip("\"'") for name, value in pairs}


def _vhost_redirects(legal: dict[str, str]) -> dict[str, str]:
    vhost = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVER))["vhosts"]["default"]
    return dict(
        re.findall(
            r'location = (\S+) \{\s*return 302 "([^"]+)";',
            _render(vhost["extra_template"], legal),
        )
    )


class TestFiderLinksTheGeneratedPages(unittest.TestCase):
    def test_fider_gets_both_addresses_or_none(self) -> None:
        privacy = f"{PAGES['privacy']}#{SITE}"
        self.assertEqual(
            {"LEGAL_TERMS_URL": PAGES["imprint"], "LEGAL_PRIVACY_URL": privacy},
            _legal_options(PAGES),
        )
        for name, legal in (
            ("the legal role is not deployed", {}),
            ("Fider hides both links when one is missing", {"imprint": "https://x"}),
        ):
            with self.subTest(name):
                self.assertEqual({}, _legal_options(legal))

    def test_the_links_of_the_dialogs_stay_in_the_network_of_the_visitor(self) -> None:
        self.assertEqual(
            {
                "/terms": "http://html.onion/legal/imprint.html",
                "/privacy": f"http://html.onion/legal/privacy.html#{SITE}",
            },
            _vhost_redirects(PAGES),
        )

    def test_fider_answers_its_own_pages_while_the_legal_role_is_away(self) -> None:
        self.assertEqual({}, _vhost_redirects({}))


if __name__ == "__main__":
    unittest.main()
