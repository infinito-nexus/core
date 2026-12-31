# covers: roles/web-app-phpmyadmin/templates/** roles/web-app-phpmyadmin/vars/main.yml roles/web-app-phpmyadmin/meta/** roles/sys-svc-rdbms/templates/** plugins/lookup/database.py tests/integration/infrastructure/kubernetes/_render.py
from __future__ import annotations

import unittest

from tests.integration.infrastructure.kubernetes import _render
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.kubernetes.compose import parse_env_file
from utils.modes import COMPOSE, KUBERNETES, SWARM
from utils.roles.mapping import ROLE_FILE_META_VARIANTS, ROLE_FILE_TEMPL_COMPOSE

ROLE = "web-app-phpmyadmin"
ENV = "templates/env.j2"
DATABASE_ENV = "sys-svc-rdbms/templates/env/mariadb.env.j2"


def _own_database() -> int:
    """
    Returns:
        The index of the variant that brings its own database.
    """
    variants = load_yaml_any(str(_render.ROLES / ROLE / ROLE_FILE_META_VARIANTS))
    (index,) = [
        index
        for index, variant in enumerate(variants)
        if not variant["services"]["mariadb"]["shared"]
    ]
    return index


class TestDatabaseHost(unittest.TestCase):
    def test_phpmyadmin_reaches_the_database_of_its_own_stack(self) -> None:
        for mode in (COMPOSE, SWARM, KUBERNETES):
            with self.subTest(mode):
                templar = _render._templar(ROLE, _own_database(), mode)
                env = _render._text(templar, _render.ROLES / ROLE / ENV)
                compose = _render._text(
                    templar, _render.ROLES / ROLE / ROLE_FILE_TEMPL_COMPOSE
                )
                self.assertIn(
                    parse_env_file(env, ENV)["PMA_HOST"],
                    load_yaml_str(compose)["services"],
                )

    def test_the_automatic_login_takes_the_password_of_that_database(self) -> None:
        for mode in (COMPOSE, SWARM, KUBERNETES):
            with self.subTest(mode):
                templar = _render._templar(ROLE, _own_database(), mode)
                own = templar.available_variables["applications"][ROLE]
                own["services"]["phpmyadmin"]["autologin"] = True
                own["secrets"]["credentials"]["database_password"] = (
                    "of-the-own-database"
                )
                app, database = (
                    parse_env_file(_render._text(templar, _render.ROLES / path), ENV)
                    for path in (f"{ROLE}/{ENV}", DATABASE_ENV)
                )
                self.assertEqual(
                    app["PMA_PASSWORD"].strip('"'), database["MYSQL_ROOT_PASSWORD"]
                )


if __name__ == "__main__":
    unittest.main()
