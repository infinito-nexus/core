import re
import unittest
from types import SimpleNamespace

from ansible.plugins.filter.core import regex_findall
from jinja2 import Environment, FunctionLoader, select_autoescape

from utils import PROJECT_ROOT
from utils.cache.files import read_text

ROLE = "web-app-romm"
TEMPLATE = f"roles/{ROLE}/templates/nginx/vhost_extra.conf.j2"
CDN = "https://cdn.example.org"
MATOMO = "https://matomo.example.org"


def _picture_sources(menu, logo):
    """Return the hosts the second policy of the vhost admits for pictures.

    Args:
        menu: whether the platform bar is on the page.
        logo: address of the platform logo.
    """
    answers = {
        ("config", "services.matomo.enabled"): True,
        ("config", "services.menu.enabled"): menu,
        ("tls", "url.origin"): MATOMO,
    }

    def lookup(plugin, *terms, **_):
        if plugin == "cdn":
            return SimpleNamespace(urls=SimpleNamespace(root=CDN))
        if plugin == "network_url":
            return terms[0]
        return answers.get((plugin, terms[-1]), "")

    env = Environment(
        loader=FunctionLoader(
            lambda name: read_text(str(PROJECT_ROOT / name)) if name == TEMPLATE else ""
        ),
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = bool
    env.filters["regex_findall"] = regex_findall
    rendered = env.get_template(TEMPLATE).render(
        application_id=ROLE,
        lookup=lookup,
        service_provider={"platform": {"logo": logo}},
        ROMM_OIDC_ENABLED=False,
    )
    return re.search(r'"img-src ([^"]*)"', rendered).group(1).split()


class TestPicturePolicy(unittest.TestCase):
    def test_the_bar_may_load_the_platform_logo(self):
        sources = _picture_sources(True, "https://file.example.org/assets/logo.png")
        self.assertIn("https://file.example.org", sources)

    def test_without_the_bar_no_logo_host_is_admitted(self):
        sources = _picture_sources(False, "https://file.example.org/assets/logo.png")
        self.assertNotIn("https://file.example.org", sources)

    def test_a_logo_of_the_page_itself_adds_no_host(self):
        self.assertEqual(
            _picture_sources(True, "/img/logo.png"),
            _picture_sources(False, "/img/logo.png"),
        )


if __name__ == "__main__":
    unittest.main()
