from __future__ import annotations

import shlex
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.templating.ansible import _trust_as_template

TASKS = PROJECT_ROOT / "roles/web-app-nextcloud/tasks"
ADMIN = "administrator"
ID = "a1b2c3d4e5f6g7h8i9j0k1l2m3"


def _task(path: str, fragment: str) -> dict:
    return next(
        task
        for task in load_yaml_any(str(TASKS / path), default_if_missing=[])
        if fragment in task["name"]
    )


def _render(template: str, **variables: object):
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(template))


class TestAdministratorIdentities(unittest.TestCase):
    FILE = "02_manager_ops/07_admin_identities.yml"

    def _identities(self, answer: str) -> list[str]:
        facts = _task(self.FILE, "Build the list of Nextcloud administrator")
        return _render(
            facts["set_fact"]["nextcloud_administrator_identities"],
            NEXTCLOUD_ADMINISTRATOR_USERNAME=ADMIN,
            nextcloud_admin_ldap_search={"stdout": answer},
        )

    def test_the_directory_account_of_the_administrator_is_taken(self):
        self.assertEqual(
            self._identities("Platform Admin (administrator)"), ["administrator"]
        )
        self.assertEqual(
            self._identities("Platform Admin (administrator_4711)"),
            ["administrator", "administrator_4711"],
        )

    def test_a_person_with_a_similar_name_is_not_taken(self):
        for line in (
            "Administrator Miller (miller)",
            "administrator (miller)",
            "Someone (administrators)",
            "Someone (administrator_4711) (miller)",
            "Someone (administrator.old)",
            "Someone ($(id))",
        ):
            with self.subTest(line=line):
                self.assertEqual(self._identities(line), ["administrator"])

    def test_an_identity_stays_one_word_of_the_command(self):
        command = _render(
            _task(self.FILE, "Ensure all Nextcloud administrator identities")["shell"],
            NEXTCLOUD_DOCKER_EXEC_OCC="occ",
            item="a; id",
        )
        self.assertEqual(shlex.split(command), ["occ", "group:adduser", "admin", "a; id"])


class TestMattermostToken(unittest.TestCase):
    FILE = "addons/integration_mattermost_provision.yml"

    def _accepted(self, token: str, token_id: str) -> bool:
        conditions = _task(self.FILE, "Refuse a token answer")["ansible.builtin.assert"]
        return _render(
            "{{ ((" + ") and (".join(conditions["that"]) + ")) | bool }}",
            nextcloud_mm_token=token,
            nextcloud_mm_token_id=token_id,
        )

    def test_only_ids_of_mattermost_pass(self):
        self.assertTrue(self._accepted(ID, ID))
        for odd in (ID + "\nid", ID + "\n", "x; id", "", ID.upper()):
            with self.subTest(odd=odd):
                self.assertFalse(self._accepted(odd, ID))
                self.assertFalse(self._accepted(ID, odd))


class TestPartnerSecret(unittest.TestCase):
    PARTNERS = (
        ("addons/integration_gitlab_provision.yml", "nextcloud_gl_client_secret_current"),
        (
            "addons/integration_zammad_provision.yml",
            "nextcloud_zammad_client_secret_current",
        ),
    )

    def _first_line(self, path: str, register: str, secret: str) -> str:
        stdin = next(
            task["ansible.builtin.shell"]["stdin"]
            for task in load_yaml_any(str(TASKS / path), default_if_missing=[])
            if register in str(task.get("ansible.builtin.shell"))
            and "stdin" in task["ansible.builtin.shell"]
        )
        return _render(stdin.splitlines()[0], **{register: {"stdout": secret}})

    def test_the_partner_learns_only_whether_a_secret_exists(self):
        for path, register in self.PARTNERS:
            with self.subTest(path=path):
                self.assertEqual(
                    str(self._first_line(path, register, "stored\nputs 1")), "1"
                )
                self.assertEqual(self._first_line(path, register, " \n"), "")


if __name__ == "__main__":
    unittest.main()
