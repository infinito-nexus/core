from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_VOLUMES, ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-bkp-volume-2-local"
TEST_ENV = ROLE / "templates" / "test.env.j2"
VARS = ROLE / ROLE_FILE_VARS_MAIN
ENV_KEY = "BKP_TEST_VOLUMES_CODE_DERIVED"
DOCS = "docs_docs_sites"
LOKI = "loki_data"


class TestWiring(unittest.TestCase):
    def test_the_env_renders_the_list_the_lookup_selects(self) -> None:
        line = next(
            line
            for line in read_text(str(TEST_ENV)).splitlines()
            if line.startswith(f"{ENV_KEY}=")
        )
        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        self.assertEqual(
            env.from_string(line).render(
                BKP_VOLUME_2_LOCAL_VOLUMES_CODE_DERIVED=[DOCS, LOKI]
            ),
            f"{ENV_KEY}={DOCS},{LOKI}",
        )
        self.assertEqual(
            load_yaml_any(str(VARS))["BKP_VOLUME_2_LOCAL_VOLUMES_CODE_DERIVED"],
            "{{ lookup('backup_volume', 'derived') }}",
        )

    def test_the_docs_site_volume_is_declared_code_derived(self) -> None:
        volumes = load_yaml_any(
            str(PROJECT_ROOT / "roles" / "web-app-docs" / ROLE_FILE_META_VOLUMES)
        )
        self.assertEqual(volumes["docs_sites"].get("derived"), "code")
        self.assertIs(volumes["docs_sites"].get("backup"), False)


if __name__ == "__main__":
    unittest.main()
