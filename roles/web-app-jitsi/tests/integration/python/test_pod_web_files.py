# covers: roles/web-app-jitsi/** tests/integration/infrastructure/kubernetes/** utils/** group_vars/** plugins/**
from __future__ import annotations

import unittest

from ansible.template import trust_as_template

from tests.integration.infrastructure.kubernetes import _render
from utils.cache.variants import get_variants
from utils.cache.yaml import load_yaml_str
from utils.modes import KUBERNETES
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-jitsi"
CONFIG = "/config"
WRITTEN = """{{
    ((JITSI_DESIGN_FILES if JITSI_DESIGN_ENABLED | bool else [])
     + (JITSI_KEYCLOAK_ADAPTER_WEB_FILES if JITSI_KEYCLOAK_ADAPTER_ENABLED | bool else []))
    | map(attribute='dest') | map('regex_replace', '^', JITSI_WEB_CONFIG_HOST_PATH ~ '/') | list
    + ([JITSI_INTERFACE_CONFIG_HOST_PATH] if JITSI_DESIGN_TITLE is string else [])
}}"""


class TestPodWebFiles(unittest.TestCase):
    def test_the_pod_mounts_each_written_file_where_nginx_reads_it(self) -> None:
        variants = range(
            len(get_variants(roles_dir=_render.ROLES, readonly=True)[ROLE])
        )
        seen = 0
        for variant in variants:
            with self.subTest(variant=variant):
                templar = _render._templar(ROLE, variant, KUBERNETES)
                written = templar.template(trust_as_template(WRITTEN))
                folder = templar.template(
                    trust_as_template("{{ JITSI_WEB_CONFIG_HOST_PATH }}")
                )
                text = _render._text(
                    templar, _render.ROLES / ROLE / ROLE_FILE_TEMPL_COMPOSE
                )
                model = load_yaml_str(text)
                mounted = {
                    model["configs"][mount["source"]]["file"]: mount["target"]
                    for mount in model["services"]["web"].get("configs", ())
                }
                self.assertEqual(
                    mounted, {path: path.replace(folder, CONFIG, 1) for path in written}
                )
                seen += len(mounted)
        self.assertGreater(seen, 0)


if __name__ == "__main__":
    unittest.main()
