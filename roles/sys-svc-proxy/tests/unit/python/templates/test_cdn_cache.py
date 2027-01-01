# covers: roles/sys-svc-proxy/templates/cdn.conf.j2 roles/sys-front-inj-menu/templates/body_sub.j2 roles/sys-front-inj-menu/vars/main.yml plugins/lookup/cdn.py
from __future__ import annotations

import re
import unittest
from typing import Any

from jinja2 import Environment, StrictUndefined, select_autoescape

from plugins.lookup.cdn import SAME_ORIGIN_PATH, _cdn_paths, _to_url_tree
from utils.cache.files import read_text

from . import PROJECT_ROOT

ROLES = PROJECT_ROOT / "roles"
RULE = re.compile(r'if \(\$uri ~ "([^"]+)"\) \{\s*set (\$\w+) "([^"]+)";\s*\}')
SENT = re.compile(r"add_header Cache-Control (\$\w+) always;")
SOURCE = re.compile(r'src="([^"?]+)')


def _lookup(name: str, *terms: Any) -> Any:
    if name == "local_mtime_qs":
        return "?version=1"
    if name == "nginx":
        return "/var/www/cdn/"
    if name == "cdn":
        paths = _cdn_paths("/var/www/cdn", terms[0], "latest")
        return {
            **paths,
            "relative_urls": _to_url_tree(paths, paths["root"], SAME_ORIGIN_PATH),
        }
    raise AssertionError(f"unexpected lookup {name}{terms}")


def _render(template: str, **variables: Any) -> str:
    environment = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters["network_of"] = lambda _domain: "tor"
    environment.filters["regex_replace"] = lambda value, old, new: re.sub(
        old, new, value
    )
    return environment.from_string(read_text(str(ROLES / template))).render(
        lookup=_lookup, **variables
    )


def _cache_control(address: str) -> list[str]:
    """
    Args:
        address: a path below the CDN path of a site.

    Returns:
        The values of ``Cache-Control`` a site sends with the file; nginx
        leaves a header with an empty value out.
    """
    conf = _render("sys-svc-proxy/templates/cdn.conf.j2")
    held = {
        name: value
        for rule, name, value in RULE.findall(conf)
        if re.search(rule, address)
    }
    return [held[name] for name in SENT.findall(conf) if name in held]


class TestCdnCache(unittest.TestCase):
    def test_a_browser_asks_again_for_the_menu_and_keeps_the_versioned_script(
        self,
    ) -> None:
        tags = _render(
            "sys-front-inj-menu/templates/body_sub.j2",
            domain="app.example.org",
            menu_code_one_liner="",
            INJ_MENU_JS_URL=_lookup("cdn", "web-svc-menu")["relative_urls"]["role"][
                "release"
            ]["js"],
            INJ_MENU_DEFINITION_FILE="",
            INJ_MENU_BAR_SCRIPT_FILE="",
        )
        menu, script = SOURCE.findall(tags)
        self.assertEqual(_cache_control(menu), ["no-cache"])
        self.assertEqual(_cache_control(script), [])


if __name__ == "__main__":
    unittest.main()
