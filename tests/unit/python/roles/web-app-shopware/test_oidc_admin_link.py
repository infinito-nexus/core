from __future__ import annotations

import json
import shlex
import unittest
import unittest.mock

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import filter_loader, lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/web-app-shopware/tasks/setup/oidc.yml"
ADMIN = "platformadmin"
KEYCLOAK_ID = "6f1c0d3e-8b5a-4f0e-9d2c-1a7b3c5e9f00"
KCADM_USERS = [
    {"id": "decoy-id", "username": ADMIN + "2"},
    {"id": KEYCLOAK_ID, "username": ADMIN},
]
LOOKUP = "kcadm.sh get users"
PICK = "keycloak_user_id("
CLIENT_SCRIPT = "files/php/oidc/client.php"
SHOPWARE = {
    "SHOPWARE_USER": "www-data",
    "SHOPWARE_API_BASE": "http://127.0.0.1:8000",
    "SHOPWARE_OIDC_INTERNAL_BASE": "http://keycloak:8080",
    "SHOPWARE_WEB_LOCAL_CID": "shopware-web",
    "SHOPWARE_KEYCLOAK_LOCAL_CID": "keycloak",
    "OIDC": {
        "URL": "https://auth.example.test",
        "CLIENT": {"REALM": "infinito", "ID": "shopware", "SECRET": "s"},
    },
}

filter_loader.add_directory(str(PROJECT_ROOT / "plugins/filter"))


class _Users(LookupBase):
    def run(self, terms, variables=None, **kwargs):
        assert list(terms) == ["platform_administrator"], terms
        return [{"username": ADMIN, "password": "pw", "email": "admin@example.test"}]


def _render(expression: str, **variables):
    real_get = lookup_loader.get

    def get(name, *args, **kwargs):
        if name == "users":
            return _Users()
        return real_get(name, *args, **kwargs)

    templar = Templar(loader=DataLoader(), variables=variables)
    with unittest.mock.patch.object(lookup_loader, "get", side_effect=get):
        return templar.template(_trust_as_template(expression))


def _tasks() -> list[dict]:
    return load_yaml_any(str(TASKS), default_if_missing=[])


def _task(fragment: str) -> dict:
    matches = [t for t in _tasks() if fragment in json.dumps(t)]
    assert len(matches) == 1, f"{TASKS} must hold '{fragment}' in exactly one task"
    return matches[0]


def _shell(task: dict) -> str:
    shell = task["ansible.builtin.shell"]
    return shell["cmd"] if isinstance(shell, dict) else shell


def _client_environment() -> dict[str, str]:
    lookup = _task(LOOKUP)
    kcadm = {lookup["register"]: {"stdout": json.dumps(KCADM_USERS)}}
    facts = {
        name: _render(expression, **SHOPWARE, **kcadm)
        for name, expression in _task(PICK)["ansible.builtin.set_fact"].items()
    }
    argv = shlex.split(_render(_shell(_task(CLIENT_SCRIPT)), **SHOPWARE, **facts))
    return dict(
        argv[i + 1].split("=", 1)
        for i, token in enumerate(argv)
        if token == "-e" and "=" in argv[i + 1]
    )


class TestTheAdminIsLinkedToItsKeycloakUser(unittest.TestCase):
    def test_the_client_script_receives_the_keycloak_id_of_the_admin(self):
        environment = _client_environment()
        self.assertEqual(environment["OIDC_ADMIN_SUBJECT"], KEYCLOAK_ID)
        self.assertEqual(environment["ADMIN_USER"], ADMIN)

    def test_keycloak_is_asked_for_the_admin_in_the_client_realm(self):
        argv = shlex.split(_render(_shell(_task(LOOKUP)), **SHOPWARE))
        self.assertEqual(argv[-3:], ["_", "infinito", ADMIN])

    def test_keycloak_is_asked_on_its_own_node_before_the_client_is_written(self):
        lookup = _task(LOOKUP)
        self.assertIn("SHOPWARE_KEYCLOAK_HOST_NODE", lookup["delegate_to"])
        tasks = _tasks()
        self.assertLess(tasks.index(lookup), tasks.index(_task(PICK)))
        self.assertLess(tasks.index(_task(PICK)), tasks.index(_task(CLIENT_SCRIPT)))


if __name__ == "__main__":
    unittest.main()
