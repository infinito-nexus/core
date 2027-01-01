# covers: roles/web-app-stalwart/** tests/integration/infrastructure/kubernetes/** plugins/** utils/** group_vars/**

from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes import _render
from utils.cache.yaml import load_yaml_str
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-stalwart"
DATABASE = "/var/roundcube/db"


class TestWebmailDatabase(unittest.TestCase):
    def test_the_folder_of_the_database_is_a_volume_in_every_mode(self) -> None:
        for mode in (COMPOSE, SWARM, KUBERNETES):
            with self.subTest(mode=mode):
                templar = _render._templar(ROLE, 1, mode)
                compose = _render.ROLES / ROLE / ROLE_FILE_TEMPL_COMPOSE
                model = load_yaml_str(_render._text(templar, compose))
                named = [
                    mount.split(":")[0]
                    for mount in model["services"]["webmail"]["volumes"]
                    if isinstance(mount, str) and mount.split(":")[1] == DATABASE
                ]
                self.assertEqual(len(named), 1)
                self.assertIn(named[0], model["volumes"])


if __name__ == "__main__":
    unittest.main()
