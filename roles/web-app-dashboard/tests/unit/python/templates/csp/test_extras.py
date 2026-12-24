from __future__ import annotations

import json
import unittest

from ansible.plugins.filter.core import regex_search
from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_str

from . import PROJECT_ROOT

APP = "web-app-dashboard"
EXTRAS = f"roles/{APP}/templates/csp/extras.yml.j2"
NODE_FILE = "https://file.example.test"
ONION_FILE = "http://file.exampleonion.onion"
LOGO = f"{NODE_FILE}/assets/img/logo.png"
FAVICON = f"{NODE_FILE}/assets/img/favicon.ico"
DESIGN_LOGO = "/srv/logo.svg"


def _render(
    logo: str | None,
    favicon: str,
    *,
    design: bool,
    design_logo: str | bool,
    onion: bool,
) -> list[str]:
    """
    Args:
        logo: the platform logo of the inventory.
        favicon: the platform favicon of the inventory.
        design: whether the design service is enabled.
        design_logo: the logo the design resolves, ``False`` when it is off.
        onion: whether the vhost being rendered is the onion one.

    Returns:
        The ``img-src`` sources of the extras file.
    """

    def lookup(name, *terms):
        if (name, *terms) == ("config", APP, "services.design.enabled"):
            return design
        if (name, *terms) == ("design", APP):
            return {"logo": design_logo}
        if name == "network_url":
            return terms[0].replace(NODE_FILE, ONION_FILE) if onion else terms[0]
        raise AssertionError(f"unexpected lookup {name} {terms}")

    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        trim_blocks=True,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters["bool"] = bool
    env.filters["to_json"] = json.dumps
    env.filters["regex_search"] = regex_search
    env.globals["lookup"] = lookup
    rendered = env.get_template(EXTRAS).render(
        application_id=APP,
        service_provider={"platform": {"logo": logo, "favicon": favicon}},
    )
    return load_yaml_str(rendered)["img-src"]


class TestDashboardCspExtras(unittest.TestCase):
    def test_the_platform_logo_and_favicon_name_their_origin_once(self) -> None:
        self.assertEqual(
            _render(
                LOGO,
                FAVICON,
                design=False,
                design_logo=DESIGN_LOGO,
                onion=False,
            ),
            ["data:", NODE_FILE],
        )

    def test_a_branding_of_the_inventory_names_both_origins(self) -> None:
        self.assertEqual(
            _render(
                "HTTPS://brand.example.net/a/logo.png?v=2",
                "//icons.example.net/f",
                design=False,
                design_logo=DESIGN_LOGO,
                onion=False,
            ),
            ["data:", "HTTPS://brand.example.net", "https://icons.example.net"],
        )

    def test_an_onion_vhost_names_the_onion_origin(self) -> None:
        self.assertEqual(
            _render(
                LOGO,
                FAVICON,
                design=False,
                design_logo=DESIGN_LOGO,
                onion=True,
            ),
            ["data:", ONION_FILE],
        )

    def test_the_design_logo_replaces_the_platform_logo(self) -> None:
        self.assertEqual(
            _render(
                LOGO,
                FAVICON,
                design=True,
                design_logo=DESIGN_LOGO,
                onion=False,
            ),
            ["data:"],
        )

    def test_a_design_without_logo_keeps_the_platform_logo(self) -> None:
        self.assertEqual(
            _render(LOGO, FAVICON, design=True, design_logo=False, onion=False),
            ["data:", NODE_FILE],
        )

    def test_images_without_a_host_add_no_source(self) -> None:
        for logo in ("data:image/png;base64,AAAA", None):
            with self.subTest(logo=logo):
                self.assertEqual(
                    _render(
                        logo,
                        "/static/f.ico",
                        design=False,
                        design_logo=DESIGN_LOGO,
                        onion=False,
                    ),
                    ["data:"],
                )


if __name__ == "__main__":
    unittest.main()
