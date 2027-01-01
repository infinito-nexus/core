# covers: roles/svc-db-openldap/tasks/04_users.yml roles/svc-db-openldap/filter_plugins/ldap_user_entries.py
from __future__ import annotations

import shutil
import tempfile
import unittest
from itertools import takewhile
from pathlib import Path
from typing import Any

from tests.utils import PROJECT_ROOT
from tests.utils.role.play import play_with_fake_container
from utils.cache.yaml import load_yaml_any

ROLE = PROJECT_ROOT / "roles" / "svc-db-openldap"
WRITES = "community.general.ldap_entry"


def _before_the_first_write(users: dict[str, dict[str, str]]) -> dict[str, Any]:
    """Args:
        users: the username and the address of each user of the inventory.

    Returns:
        What a deploy did with these users up to its first write.
    """
    tasks = load_yaml_any(ROLE / "tasks" / "04_users.yml")
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        (base / "filter_plugins").symlink_to(ROLE / "filter_plugins")
        return play_with_fake_container(
            base,
            Path("/bin/true"),
            list(takewhile(lambda task: WRITES not in task, tasks)),
            {"OPENLDAP_USERS": users},
        )


def _user(username: str, email: str) -> dict[str, str]:
    return {
        "username": username,
        "email": email,
        "firstname": "First",
        "lastname": "Last",
        "uid": "10001",
        "gid": "10001",
    }


@unittest.skipUnless(shutil.which("ansible-playbook"), "ansible-playbook not found")
class TestOneNamePerPerson(unittest.TestCase):
    def test_a_name_of_two_users_stops_the_deploy_before_it_writes(self) -> None:
        alice = _user("alice", "alice@shop.example")
        doubles = {
            "address as username": _user("alice@shop.example", "bob@shop.example"),
            "address in capitals": _user("bob", "Alice@Shop.example"),
            "username in capitals": _user("Alice", "bob@shop.example"),
        }
        for case, bob in doubles.items():
            with self.subTest(case=case):
                run = _before_the_first_write({"alice": alice, "bob": bob})
                self.assertNotEqual(0, run["rc"], run["output"])
                self.assertIn("alice and bob", run["output"])
                self.assertNotIn("shop.example", run["output"])

    def test_the_address_of_a_user_may_be_its_own_username(self) -> None:
        run = _before_the_first_write(
            {
                "alice": _user("alice@shop.example", "alice@shop.example"),
                "bob": _user("bob", "bob@shop.example"),
            }
        )
        self.assertEqual(0, run["rc"], run["output"])


if __name__ == "__main__":
    unittest.main()
