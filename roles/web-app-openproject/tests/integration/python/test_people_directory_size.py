# covers: roles/web-app-openproject/tasks/utils/integration.yml
# covers: roles/web-app-openproject/tests/integration/python/fixtures/_container.py
# covers: roles/web-app-taiga/tasks/utils/integration.yml
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

CONTAINER = Path(__file__).parent / "fixtures" / "_container.py"
LONGEST_KEYCLOAK_FIELD = 255
CALLED = {
    "openproject": {
        "OPENPROJECT_WEB_LOCAL_CID": "web",
        "OPENPROJECT_WEB_HOST_NODE": "localhost",
    },
    "taiga": {
        "TAIGA_MANAGER_LOCAL_CID": "manager",
        "TAIGA_MANAGER_HOST_NODE": "localhost",
        "TAIGA_SUPERUSER_NAME": "administrator",
    },
}


def _realm(size: int, length: int) -> list[dict]:
    """Args:
        size: number of people.
        length: characters the username and the address of each have at least.

    Returns:
        The people as ``utils/directory_users.yml`` of web-app-keycloak reports them.
    """
    return [
        {
            "id": f"{index:036d}",
            "username": f"person{index}".ljust(length, "u"),
            "email": f"person{index}@example.org".rjust(length, "e"),
            "emailVerified": True,
        }
        for index in range(size)
    ]


def _run(root: Path, application: str, people: list[dict]) -> tuple[dict, list, dict]:
    """Args:
        root: an empty directory.
        application: whose account is made, ``openproject`` or ``taiga``.
        people: the users of the realm.

    Returns:
        The run, the order of each call, and who is who afterwards.
    """
    role = PROJECT_ROOT / "roles" / f"web-app-{application}"
    services = load_yaml_any(str(role / ROLE_FILE_META_SERVICES))
    (block,) = load_yaml_any(str(role / "tasks" / "utils" / "integration.yml"))
    tasks = [
        task for task in block["block"] if "ansible.builtin.include_tasks" not in task
    ]
    kept = {
        "content": f"{{{{ {application}_integration_people | to_json }}}}",
        "dest": str(root / "people.json"),
        "mode": "0600",
    }
    (root / "files").symlink_to(role / "files")
    run = play_with_fake_container(
        root,
        CONTAINER,
        [*tasks, {"ansible.builtin.copy": kept}],
        {
            **CALLED[application],
            f"{application.upper()}_PEOPLE_PER_CALL": services[application][
                "people_per_call"
            ],
            f"{application}_integration": {"token": "t", "people": people},
            "MASK_CREDENTIALS_IN_LOGS": False,
        },
    )
    orders = read_text(str(root / "calls")).splitlines()
    held = root / "people.json"
    return (
        run,
        [json.loads(order) for order in orders],
        json.loads(read_text(str(held))) if held.is_file() else {},
    )


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestPeopleDirectorySize(unittest.TestCase):
    def _assert_all_arrive(self, people: list[dict]) -> None:
        for application in CALLED:
            with (
                self.subTest(application=application, people=len(people)),
                tempfile.TemporaryDirectory() as tmp,
            ):
                run, orders, held = _run(Path(tmp), application, people)

                self.assertEqual(run["rc"], 0, run["output"][-2000:])
                self.assertEqual(
                    [one for order in orders for one in order["people"]], people
                )
                self.assertEqual({order["token"] for order in orders}, {"t"})
                self.assertEqual(held, {one["username"]: one["id"] for one in people})

    def test_a_directory_past_the_limit_of_one_variable_arrives_whole(self) -> None:
        self._assert_all_arrive(_realm(2000, 0))

    def test_people_with_the_longest_names_keycloak_stores_arrive(self) -> None:
        self._assert_all_arrive(_realm(400, LONGEST_KEYCLOAK_FIELD))

    def test_a_realm_without_people_still_gets_the_account(self) -> None:
        self._assert_all_arrive([])


if __name__ == "__main__":
    unittest.main()
