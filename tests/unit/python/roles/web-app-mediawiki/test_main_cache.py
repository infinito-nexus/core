from __future__ import annotations

import re
import unittest

from jinja2 import ChainableUndefined, Environment, FileSystemLoader, select_autoescape

from utils.cache.files import PROJECT_ROOT

TEMPLATE = "roles/web-app-mediawiki/templates/LocalSettings.php.j2"
MAIN_CACHE = re.compile(r"^\$wgMainCacheType = (\w+);$", re.MULTILINE)
CACHES_EVERY_REPLICA_SHARES = {"CACHE_DB", "CACHE_MEMCACHED"}
MEDIAWIKI_CACHE_TYPES = CACHES_EVERY_REPLICA_SHARES | {
    "CACHE_ACCEL",
    "CACHE_ANYTHING",
    "CACHE_NONE",
}


def _lookup(name, *_args, **_kwargs):
    if name in ("config", "debug"):
        return False
    if name in ("network_siblings", "network_urls"):
        return []
    return ""


def _main_cache(swarm: bool) -> str:
    """Render LocalSettings.php and return its main cache type.

    Args:
        swarm: value of IS_SWARM_MODE.
    """
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=ChainableUndefined,
        autoescape=select_autoescape(),
    )
    env.filters["bool"] = bool
    for name in ("urlsplit", "network_of", "regex_replace", "to_json"):
        env.filters[name] = lambda value, *_args: value
    rendered = env.get_template(TEMPLATE).render(
        lookup=_lookup,
        application_id="web-app-mediawiki",
        IS_SWARM_MODE=swarm,
    )
    found = MAIN_CACHE.findall(rendered)
    if len(found) != 1:
        raise AssertionError(f"expected one $wgMainCacheType, found {found}")
    return found[0]


class TestMainCache(unittest.TestCase):
    def test_swarm_replicas_share_the_main_cache(self):
        self.assertIn(_main_cache(swarm=True), CACHES_EVERY_REPLICA_SHARES)

    def test_both_modes_render_a_mediawiki_cache_type(self):
        for swarm in (False, True):
            with self.subTest(swarm=swarm):
                self.assertIn(_main_cache(swarm=swarm), MEDIAWIKI_CACHE_TYPES)


if __name__ == "__main__":
    unittest.main()
