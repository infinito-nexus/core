"""PIXELFED_CADDY_ACCESS_LOG_HOST renders to an absolute file path with a directory.

The staging task creates ``dirname`` of this path on the stack host, so a value
that stays unrendered Jinja (as the raw ``meta/volumes.yml`` source does when
read back through ``lookup('volume')``) has an empty directory and fails the
deploy, also when Pixelfed only runs as another app's dependency.
"""

from __future__ import annotations

import importlib.util
import posixpath
import unittest

import jinja2
from ansible.plugins.filter.core import path_join

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

ROLE_VARS = load_yaml(
    str(PROJECT_ROOT / "roles" / "web-app-pixelfed" / ROLE_FILE_VARS_MAIN)
)
_spec = importlib.util.spec_from_file_location(
    "lookup_container", PROJECT_ROOT / "plugins/lookup/container.py"
)
_container = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_container)
_spec = importlib.util.spec_from_file_location(
    "lookup_volume", PROJECT_ROOT / "plugins/lookup/volume.py"
)
_volume = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_volume)
LOOKUPS = {"container": _container.LookupModule, "volume": _volume.LookupModule}


def _rendered(play_vars: dict[str, str]) -> str:
    context = {**play_vars, "application_id": ROLE_VARS["application_id"]}
    env = jinja2.Environment(autoescape=True, undefined=jinja2.StrictUndefined)
    env.filters["path_join"] = path_join

    def lookup(name: str, *terms: str):
        return LOOKUPS[name]().run(list(terms), variables=context)[0]

    env.globals["lookup"] = lookup
    return env.from_string(ROLE_VARS["PIXELFED_CADDY_ACCESS_LOG_HOST"]).render(context)


class TestCaddyAccessLogHost(unittest.TestCase):
    def test_the_host_path_is_absolute_inside_the_pixelfed_instance(self):
        for primary in ("web-app-pixelfed", "web-app-openpost"):
            with self.subTest(primary=primary):
                path = _rendered(
                    {"application_id": primary, "DIR_COMPOSITIONS": "/opt/compose/"}
                )
                self.assertTrue(posixpath.isabs(path), path)
                self.assertEqual(path, "/opt/compose/pixelfed/access-log.caddyfile")
                self.assertEqual(posixpath.dirname(path), "/opt/compose/pixelfed")


if __name__ == "__main__":
    unittest.main()
