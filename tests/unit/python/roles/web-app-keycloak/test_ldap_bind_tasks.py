from __future__ import annotations

import unittest

from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

from .templates.test_realm_import_json import LDAP_PROVIDER, realm_for

ROLE_DIR = PROJECT_ROOT / "roles/web-app-keycloak"
BIND = ROLE_DIR / "tasks/update/03_ldap/bind.yml"
BIND_VARS = {
    "bindDn": "KEYCLOAK_LDAP_BIND_DN",
    "bindCredential": "KEYCLOAK_LDAP_BIND_PW",
}
MODULE = "keycloak_kcadm_update"


class TestLdapBindTask(unittest.TestCase):
    def setUp(self):
        self.task = next(t for t in load_yaml_any(str(BIND)) if MODULE in t)
        self.args = self.task[MODULE]

    def test_it_writes_the_bind_the_realm_import_writes(self):
        bind = {var: f"rendered-{key}" for key, var in BIND_VARS.items()}
        imported = realm_for(bind)["components"][LDAP_PROVIDER][0]["config"]
        env = Environment(
            undefined=StrictUndefined,
            autoescape=select_autoescape(default_for_string=False),
        )
        for key, values in self.args["desired"]["config"].items():
            with self.subTest(key=key):
                self.assertEqual(
                    imported[key],
                    [env.from_string(value).render(**bind) for value in values],
                )


if __name__ == "__main__":
    unittest.main()
