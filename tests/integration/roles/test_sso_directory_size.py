# covers: roles/web-app-baserow/files/python/bind_sso_subjects.py
# covers: roles/web-app-baserow/tasks/01_manager_ops.yml
# covers: roles/web-app-mastodon/tasks/05_administrator.yml
# covers: roles/web-app-n8n/tasks/02_sso.yml
# covers: roles/web-app-zammad/tasks/01_manager_ops/oidc.yml
# covers: roles/web-app-keycloak/meta/services.yml
# covers: tests/integration/roles/fixtures/directory_container.sh
"""The Keycloak directory of a long-lived host reaches four roles at any size.

Linux refuses to start a program when one environment string holds 128 KiB or
more, which a directory of about 850 people reaches. The shipped tasks run in
real Ansible against a stand-in ``container`` that keeps what each call received.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import NamedTuple

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

from . import PROJECT_ROOT

ROLES = PROJECT_ROOT / "roles"
CONTAINER = Path(__file__).parent / "fixtures" / "directory_container.sh"
LONGEST_KEYCLOAK_FIELD = 255


class Consumer(NamedTuple):
    """One role that hands the directory to its container.

    Args:
        tasks: the task file, relative to the role.
        prefix: what the variables of the role start with.
        verdict: the last line its program prints after it linked somebody.
        variables: what the tasks read besides the directory.
    """

    tasks: str
    prefix: str
    verdict: str
    variables: dict


CONSUMERS = {
    "web-app-baserow": Consumer(
        "tasks/01_manager_ops.yml",
        "BASEROW",
        "BIND_STATE=changed",
        {
            "BASEROW_LOCAL_CID": "baserow",
            "BASEROW_HOST_NODE": "localhost",
            "BASEROW_DJANGO_SETTINGS_MODULE": "settings",
            "BASEROW_BOOTSTRAP_ADMIN_USERNAME": "administrator",
            "BASEROW_BOOTSTRAP_ADMIN_EMAIL": "administrator@example.org",
            "BASEROW_PYTHON": "/python",
            "BASEROW_MANAGE_PY": "/manage.py",
            "BASEROW_SSO_BIND_BATCH_SIZE": 200,
        },
    ),
    "web-app-mastodon": Consumer(
        "tasks/05_administrator.yml",
        "MASTODON",
        "changed",
        {"MASTODON_LOCAL_CID": "mastodon"},
    ),
    "web-app-n8n": Consumer(
        "tasks/02_sso.yml",
        "N8N",
        "CHANGED",
        {
            "N8N_LOCAL_CID": "n8n",
            "N8N_HOST_NODE": "localhost",
            "N8N_NODE_MODULES": "/node_modules",
        },
    ),
    "web-app-zammad": Consumer(
        "tasks/01_manager_ops/oidc.yml",
        "ZAMMAD",
        "changed",
        {"ZAMMAD_RAILS_CONTAINER_ADDRESS": "zammad"},
    ),
}


def _person(index: int, length: int) -> dict:
    """Args:
        index: number that keeps the person apart from every other one.
        length: characters the username and the address are filled up to.

    Returns:
        One entry the way ``web-app-keycloak`` ``utils/directory_users.yml`` reports it.
    """
    name = f"person{index}"
    return {
        "username": name.ljust(length, "u"),
        "email": f"{name}@example.org".rjust(length, "e"),
        "emailVerified": True,
        "id": f"{index:036d}",
    }


def _flat(tasks: list[dict]) -> list[dict]:
    """Args:
        tasks: the tasks of a file.

    Returns:
        The same tasks with those of every block in place of the block.
    """
    return [
        inner
        for task in tasks
        for inner in (_flat(task["block"]) if "block" in task else [task])
    ]


def _run(role: str, root: Path, directory: list[dict]) -> tuple[dict, list[list[dict]]]:
    """Args:
        role: a key of CONSUMERS.
        root: an empty directory.
        directory: the ``keycloak_directory_users`` of the host.

    Returns:
        The result of the play and the directory part each call received.
    """
    consumer = CONSUMERS[role]
    variable = f"{consumer.prefix}_SSO_DIRECTORY_USERS"
    tasks = _flat(load_yaml_any(str(ROLES / role / consumer.tasks)))
    link = next(number for number, task in enumerate(tasks) if variable in str(task))
    keycloak = load_yaml_any(str(ROLES / "web-app-keycloak" / ROLE_FILE_META_SERVICES))
    (root / "files").symlink_to(ROLES / role / "files")
    (root / "variable").write_text(variable, encoding="utf-8")
    (root / "verdict").write_text(f"{consumer.verdict}\n", encoding="utf-8")
    result = play_with_fake_container(
        root,
        CONTAINER,
        tasks[link : link + 2],
        {
            **consumer.variables,
            f"{consumer.prefix}_SSO_LINK_BATCH_SIZE": keycloak["keycloak"]["users"][
                "link_batch_size"
            ],
            "MASK_CREDENTIALS_IN_LOGS": False,
            "ansible_shell_executable": "/bin/bash",
            "keycloak_directory_users": directory,
            "role_path": str(ROLES / role),
        },
    )
    received = root / "received.jsonl"
    lines = read_text(str(received)).splitlines() if received.is_file() else []
    return result, [json.loads(line) for line in lines]


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestSsoDirectorySize(unittest.TestCase):
    def test_2000_people_reach_the_container_and_every_part_is_reported(self) -> None:
        directory = [_person(index, 0) for index in range(2000)]
        for role in CONSUMERS:
            with self.subTest(role=role), tempfile.TemporaryDirectory() as tmp:
                result, received = _run(role, Path(tmp), directory)

                self.assertEqual(result["rc"], 0, result["output"][-2000:])
                self.assertEqual(
                    [entry for part in received for entry in part], directory
                )
                for number in range(1, len(received) + 1):
                    self.assertIn(f"skipped person-of-call-{number}:", result["output"])
                self.assertIn("changed=1", result["output"])

    def test_people_with_the_longest_names_keycloak_stores_fit_one_call(self) -> None:
        directory = [_person(index, LONGEST_KEYCLOAK_FIELD) for index in range(400)]
        for role in CONSUMERS:
            with self.subTest(role=role), tempfile.TemporaryDirectory() as tmp:
                result, received = _run(role, Path(tmp), directory)

                self.assertEqual(result["rc"], 0, result["output"][-2000:])
                self.assertEqual(
                    [entry for part in received for entry in part], directory
                )

    def test_a_small_or_empty_directory_takes_one_call(self) -> None:
        for role in CONSUMERS:
            for people in (3, 0):
                directory = [_person(index, 0) for index in range(people)]
                with (
                    self.subTest(role=role, people=people),
                    tempfile.TemporaryDirectory() as tmp,
                ):
                    result, received = _run(role, Path(tmp), directory)

                    self.assertEqual(result["rc"], 0, result["output"][-2000:])
                    self.assertEqual(received, [directory])

    def test_no_process_of_the_host_carries_the_people_in_its_command_line(
        self,
    ) -> None:
        directory = [_person(index, 0) for index in range(3)]
        for role in CONSUMERS:
            with self.subTest(role=role), tempfile.TemporaryDirectory() as tmp:
                result, received = _run(role, Path(tmp), directory)
                processes = read_text(str(Path(tmp) / "processes"))

                self.assertEqual(received, [directory], result["output"][-2000:])
                self.assertIn("ansible-playbook", processes)
                self.assertNotIn(directory[0]["email"], processes)


if __name__ == "__main__":
    unittest.main()
