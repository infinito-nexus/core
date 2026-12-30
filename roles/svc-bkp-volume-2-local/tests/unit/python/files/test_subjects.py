from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import read_text
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-bkp-volume-2-local"
TEST_ENV = ROLE / "templates" / "test.env.j2"
VARS = ROLE / ROLE_FILE_VARS_MAIN
LOKI_HOST = "docs_docs_sites,loki_data"
IGNORED = "registry.local:5000/grafana/promtail:3.4"
KEPT = "registry.local:5000/grafana/loki:3.4"


class TestWiring(unittest.TestCase):
    def _rendered(self, key: str, **variables: list[str]) -> str:
        line = next(
            line
            for line in read_text(str(TEST_ENV)).splitlines()
            if line.startswith(f"{key}=")
        )
        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        return env.from_string(line).render(**variables)

    def test_the_drill_reads_the_volume_list_baudolo_gets(self) -> None:
        self.assertEqual(
            self._rendered(
                "BKP_TEST_VOLUMES_NO_BACKUP",
                BKP_VOLUME_2_LOCAL_VOLUMES_DISABLED=["docs_docs_sites", "loki_data"],
            ),
            f"BKP_TEST_VOLUMES_NO_BACKUP={LOKI_HOST}",
        )
        self.assertIn(
            "--volumes-no-backup-required {{ BKP_VOLUME_2_LOCAL_VOLUMES_DISABLED",
            read_text(str(VARS)),
        )

    def test_the_drill_reads_the_image_list_baudolo_gets(self) -> None:
        self.assertEqual(
            self._rendered(
                "BKP_TEST_IMAGES_NO_BACKUP",
                BKP_VOLUME_2_LOCAL_DISABLED=[IGNORED, KEPT],
            ),
            f"BKP_TEST_IMAGES_NO_BACKUP={IGNORED},{KEPT}",
        )
        self.assertIn(
            "--images-no-backup-required {{ BKP_VOLUME_2_LOCAL_DISABLED",
            read_text(str(VARS)),
        )


if __name__ == "__main__":
    unittest.main()
