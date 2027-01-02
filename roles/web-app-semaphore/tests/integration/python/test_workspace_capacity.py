# covers: roles/web-app-semaphore/tasks/workspace_capacity.yml
# covers: roles/web-app-semaphore/tasks/utils/workspace/capacity.yml
# covers: roles/web-app-semaphore/filter_plugins/semaphore_capacity.py
# covers: roles/web-app-semaphore/files/sql/workspace/open.sql
# covers: roles/web-app-semaphore/tests/integration/python/fixtures/workspace_capacity/**
"""A server without room refuses a new customer before anything is created.

The shipped entry point runs in real Ansible against a stand-in ``container``;
the step after it stands for the first role that creates something.
"""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from tests.utils.role.play import PLAYBOOK, play_with_fake_container
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
CONTAINER = Path(__file__).parent / "fixtures" / "workspace_capacity" / "container.sh"
WORKSPACES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))["semaphore"][
    "workspaces"
]
OPEN = ROLE / "files" / "sql" / "workspace" / "open.sql"
ID = "0b6f1c2e-3d4a-4b5c-8d6e-7f8091a2b3c4"
OTHERS = [f"11111111-2222-4333-8444-{number:012d}" for number in range(3)]
ROLE_POOL = '[{"Base":"10.208.0.0/12","Size":24}]'
ONE_NETWORK_POOL = '[{"Base":"10.208.0.0/24","Size":24}]'
CREATED = "the first role creates something"
STEPS = [
    {"applications_carrier": {}},
    {
        "ansible.builtin.include_role": {
            "name": "web-app-semaphore",
            "tasks_from": "workspace_capacity",
        }
    },
    {"ansible.builtin.debug": {"msg": CREATED}},
]


@unittest.skipUnless(PLAYBOOK.exists(), "ansible-playbook is not installed")
class TestWorkspaceCapacity(unittest.TestCase):
    def setUp(self) -> None:
        self.pools = ROLE_POOL

    def apply(self, held=(), restored=(), **values) -> dict:
        """
        Args:
            held: the ids of the workspaces the server holds.
            restored: the ids of those only its database knows.
            values: role variables that differ from the shipped ones.

        Returns:
            What the play did, as ``play_with_fake_container`` tells it.
        """
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        base = Path(scratch.name) / "run"
        base.mkdir()
        (base / "roles").symlink_to(PROJECT_ROOT / "roles")
        (base / "engine").write_text(f"{self.pools} {base}\n")
        (base / "networks").write_text("bridge 172.17.0.0/16\n")
        (base / "query").write_text(read_text(str(OPEN)))
        (base / "runners").write_text("".join(f"ws-{one}\n" for one in restored))
        for workspace in held:
            folder = base / "workspaces" / f"ws-{workspace}"
            folder.mkdir(parents=True)
            (folder / "uid").write_text("64200\n")
        return play_with_fake_container(
            base,
            CONTAINER,
            STEPS,
            {
                "WORKSPACE": ID,
                "WORKSPACE_ACTION": "apply",
                "STACK_HOST": "localhost",
                "DEPLOYMENT_MODE": "compose",
                "IS_SWARM_MODE": False,
                "DIR_COMPOSITIONS": f"{base}/compose/",
                "SEMAPHORE_WORKSPACES_ENABLED": True,
                "SEMAPHORE_WORKSPACES_DIR": str(base / "workspaces"),
                "SEMAPHORE_WORKSPACES_LIMIT": WORKSPACES["limit"],
                "SEMAPHORE_WORKSPACES_RESERVE": {"memory": "1m", "disk": "1m"},
                **values,
            },
        )

    def assert_refused(self, run: dict, reason: str) -> None:
        self.assertNotEqual(run["rc"], 0)
        self.assertIn(f"No room for ws-{ID} on localhost: {reason}", run["output"])
        self.assertNotIn(CREATED, run["output"])

    def test_a_server_with_room_goes_on_to_the_first_role(self) -> None:
        run = self.apply(held=OTHERS)
        self.assertEqual(run["rc"], 0, run["output"])
        self.assertIn(CREATED, run["output"])

    def test_the_first_workspace_of_a_server_needs_no_folder_of_another(self) -> None:
        self.assertEqual(self.apply()["rc"], 0)

    def test_the_limit_of_the_inventory_stops_the_next_customer(self) -> None:
        self.assert_refused(
            self.apply(held=OTHERS, SEMAPHORE_WORKSPACES_LIMIT=3),
            "3 other workspaces are open and "
            "services.semaphore.workspaces.limit allows 3",
        )

    def test_a_workspace_of_the_server_passes_the_limit_again(self) -> None:
        run = self.apply(held=[*OTHERS, ID], SEMAPHORE_WORKSPACES_LIMIT=3)
        self.assertEqual(run["rc"], 0, run["output"])

    def test_a_restored_workspace_passes_the_limit_before_it_has_a_folder(self) -> None:
        run = self.apply(restored=[*OTHERS, ID], SEMAPHORE_WORKSPACES_LIMIT=3)
        self.assertEqual(run["rc"], 0, run["output"])

    def test_a_restored_workspace_keeps_its_place_from_a_new_customer(self) -> None:
        self.assert_refused(
            self.apply(restored=OTHERS, SEMAPHORE_WORKSPACES_LIMIT=3),
            "3 other workspaces are open",
        )

    def test_a_pool_without_two_networks_stops_the_next_customer(self) -> None:
        self.pools = ONE_NETWORK_POOL
        self.assert_refused(
            self.apply(),
            "the address pools of Docker have 1 free networks",
        )

    def test_a_full_disk_stops_the_next_customer(self) -> None:
        run = self.apply(SEMAPHORE_WORKSPACES_RESERVE={"memory": "1m", "disk": "4096t"})
        self.assertNotEqual(run["rc"], 0)
        self.assertIn("services.semaphore.workspaces.reserve.disk", run["output"])
        self.assertNotIn(CREATED, run["output"])

    def test_a_server_short_of_memory_stops_the_next_customer(self) -> None:
        run = self.apply(SEMAPHORE_WORKSPACES_RESERVE={"memory": "4096t", "disk": "1m"})
        self.assertNotEqual(run["rc"], 0)
        self.assertIn("services.semaphore.workspaces.reserve.memory", run["output"])
        self.assertNotIn(CREATED, run["output"])


if __name__ == "__main__":
    unittest.main()
