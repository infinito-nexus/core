from __future__ import annotations

import json
import shlex
import unittest
import unittest.mock

from ansible.parsing.dataloader import DataLoader
from ansible.plugins.loader import lookup_loader
from ansible.plugins.lookup import LookupBase
from ansible.template import Templar

from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

TASKS = PROJECT_ROOT / "roles/web-app-shopware/tasks/setup/oidc.yml"
ADMIN = "platformadmin"
KEYCLOAK_ID = "6f1c0d3e-8b5a-4f0e-9d2c-1a7b3c5e9f00"
SUBJECT = "roles/web-app-keycloak/tasks/utils/subject.yml"
CLIENT_WRITE = "-e OIDC_CLIENT_SECRET"
SHOPWARE = {
    "SHOPWARE_USER": "www-data",
    "SHOPWARE_ROOT": "/var/www/html",
    "SHOPWARE_WEB_LOCAL_CID": "shopware-web",
    "SHOPWARE_OIDC_CLIENT_SETTINGS": {"name": "Keycloak", "clientId": "shopware"},
    "SHOPWARE_OIDC_ADMIN_GROUP": "/roles/web-app-shopware/administrator",
    "SHOPWARE_OIDC_EDITOR_GROUP": "/roles/web-app-shopware/editor",
    "SHOPWARE_ACL_EDITOR_ROLE_NAME": "Editor",
    "SHOPWARE_ACL_EDITOR_PRIVILEGES": ["product:read"],
    "RBAC": {"GROUP": {"CLAIM": "groups"}},
    "OIDC": {
        "URL": "https://auth.example.test",
        "CLIENT": {"REALM": "infinito", "ID": "shopware", "SECRET": "s"},
    },
}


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
    facts = {"keycloak_subject": KEYCLOAK_ID}
    argv = shlex.split(_render(_shell(_task(CLIENT_WRITE)), **SHOPWARE, **facts))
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

    def test_keycloak_is_asked_for_the_admin(self):
        username = _task(SUBJECT)["vars"]["keycloak_subject_username"]
        self.assertEqual(_render(username, **SHOPWARE), ADMIN)

    def test_keycloak_is_asked_before_the_client_is_written(self):
        tasks = _tasks()
        self.assertLess(tasks.index(_task(SUBJECT)), tasks.index(_task(CLIENT_WRITE)))


class TestTheWriteReportsChanges(unittest.TestCase):
    def _changed(self, stdout: str) -> bool:
        write = _task(CLIENT_WRITE)
        return _render(
            "{{ " + write["changed_when"] + " }}",
            **{write["register"]: {"stdout": stdout}},
        )

    def test_a_run_that_only_ensures_reports_no_change(self):
        self.assertFalse(
            self._changed("ensured client c1\nensured acl_role r1\nensured rule u1\n")
        )

    def test_every_link_unlink_or_cleanup_reports_a_change(self):
        for line in (
            f"linked {ADMIN} to its Keycloak user",
            f"unlinked the Keycloak user of {ADMIN} from user u7",
            "deleted unmanaged heptacom_admin_open_auth_client_rule r9",
        ):
            with self.subTest(line=line):
                self.assertTrue(self._changed(f"ensured client c1\n{line}\n"))


if __name__ == "__main__":
    unittest.main()
