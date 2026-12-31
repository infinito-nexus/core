# covers: roles/web-app-baserow/tasks/01_manager_ops.yml
# covers: roles/web-app-baserow/vars/main.yml
# covers: roles/web-app-baserow/tests/integration/python/fixtures/container.sh
"""The Keycloak directory of a long-lived host reaches Baserow at any size.

Linux refuses to start a program when one environment string holds 128 KiB or
more, which a directory of about 900 people reaches. The shipped tasks run in
real Ansible against a stand-in ``container`` that keeps what each call received.
"""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_VARS_MAIN

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "web-app-baserow"
CONTAINER = Path(__file__).parent / "fixtures" / "container.sh"
BLOCK = "🔗 Bind the existing Baserow accounts to their Keycloak username"
KEYCLOAK_READ = "🔑 Read the Keycloak directory users"
LONGEST_KEYCLOAK_FIELD = 255


def _person(index: int, length: int = 0) -> dict:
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


def _shipped_tasks() -> list[dict]:
    """Returns:
    The tasks of the binding block behind the Keycloak read.
    """
    tasks = load_yaml_any(str(ROLE / "tasks" / "01_manager_ops.yml"))
    block = next(task["block"] for task in tasks if task["name"] == BLOCK)
    return [task for task in block if task["name"] != KEYCLOAK_READ]


def _run(
    root: Path, directory: list[dict], exit_code: int = 0
) -> tuple[int, str, list[list[dict]]]:
    """Args:
        root: an empty directory.
        directory: the ``keycloak_directory_users`` of the host.
        exit_code: what each call into the Baserow container ends with.

    Returns:
        The exit code, the output and the directory part each call received.
    """
    declared = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
    (root / "exit").write_text(str(exit_code), encoding="utf-8")
    variables = {
        **{
            name: value
            for name, value in declared.items()
            if name.startswith("BASEROW_") and "lookup(" not in str(value)
        },
        "BASEROW_BOOTSTRAP_ADMIN_USERNAME": "administrator",
        "BASEROW_BOOTSTRAP_ADMIN_EMAIL": "administrator@example.org",
        "BASEROW_LOCAL_CID": "baserow",
        "BASEROW_HOST_NODE": "localhost",
        "MASK_CREDENTIALS_IN_LOGS": False,
        "keycloak_directory_users": directory,
        "role_path": str(ROLE),
    }
    run = play_with_fake_container(root, CONTAINER, _shipped_tasks(), variables)
    received = root / "bin" / "directories.jsonl"
    return (
        run["rc"],
        run["output"],
        [json.loads(line) for line in read_text(str(received)).splitlines()]
        if received.is_file()
        else [],
    )


@unittest.skipUnless(PLAYBOOK.is_file(), f"{PLAYBOOK} is required")
class TestSsoDirectorySize(unittest.TestCase):
    def test_a_directory_past_the_limit_of_one_variable_reaches_baserow_whole(
        self,
    ) -> None:
        directory = [_person(index) for index in range(2000)]
        with tempfile.TemporaryDirectory() as tmp:
            code, output, received = _run(Path(tmp), directory)

        self.assertEqual(code, 0, output[-2000:])
        self.assertEqual([entry for part in received for entry in part], directory)
        for number in range(1, len(received) + 1):
            self.assertIn(f"skipped person-of-call-{number}:", output)
        self.assertEqual(output.count("skipped administrator:"), 1)

    def test_a_failing_part_prints_nobody_of_the_directory(self) -> None:
        directory = [_person(index) for index in range(3)]
        with tempfile.TemporaryDirectory() as tmp:
            code, output, received = _run(Path(tmp), directory, exit_code=1)

        self.assertNotEqual(code, 0, output[-2000:])
        self.assertEqual(received, [directory])
        self.assertNotIn(directory[0]["email"], output)

    def test_people_with_the_longest_names_keycloak_stores_fit_one_call(self) -> None:
        directory = [_person(index, LONGEST_KEYCLOAK_FIELD) for index in range(400)]
        with tempfile.TemporaryDirectory() as tmp:
            code, output, received = _run(Path(tmp), directory)

        self.assertEqual(code, 0, output[-2000:])
        self.assertEqual([entry for part in received for entry in part], directory)

    def test_a_small_or_empty_directory_takes_one_call(self) -> None:
        for people in (3, 0):
            directory = [_person(index) for index in range(people)]
            with self.subTest(people=people), tempfile.TemporaryDirectory() as tmp:
                code, output, received = _run(Path(tmp), directory)

                self.assertEqual(code, 0, output[-2000:])
                self.assertEqual(received, [directory])


if __name__ == "__main__":
    unittest.main()
