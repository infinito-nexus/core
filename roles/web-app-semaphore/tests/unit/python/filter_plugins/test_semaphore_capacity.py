# covers: roles/web-app-semaphore/** utils/** group_vars/all/08_networks.yml
from __future__ import annotations

import json
import unittest
from importlib.util import module_from_spec, spec_from_file_location

from ansible.errors import AnsibleFilterError

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.sizes import docker_to_bytes

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"
SERVICES = load_yaml(str(ROLE / ROLE_FILE_META_SERVICES))
ALIAS = "ws-0b6f1c2e-3d4a-4b5c-8d6e-7f8091a2b3c4"
FILTERS = ROLE / "filter_plugins" / "semaphore_capacity.py"
WORKSPACES = SERVICES["semaphore"]["workspaces"]
NETWORKS = load_yaml(str(PROJECT_ROOT / "group_vars" / "all" / "08_networks.yml"))
ROLE_POOL = json.dumps(
    [
        {"Base": pool["base"], "Size": pool["size"]}
        for pool in NETWORKS["NETWORK_DOCKER_ADDRESS_POOLS"]
    ]
)
SAMPLE_POOL = '[{"Base": "10.208.0.0/12", "Size": 24}]'
LAB_NETWORKS = [
    "bridge 172.17.0.0/16",
    "lab-1_default 172.18.0.0/16",
    "lab-2_default 172.19.0.0/16",
    "host",
    "none",
]
DOCKER_NETWORKS = [
    *(f"172.{second}.0.0/16" for second in range(17, 32)),
    *(f"192.168.{third}.0/20" for third in range(0, 256, 16)),
]
OWN = [
    f"semaphore-{ALIAS}_workspace 10.208.8.0/24",
    f"semaphore-{ALIAS}_default 10.208.9.0/24",
]
RULES = {
    "limit": 3,
    "reserve": {"memory": "1g", "disk": "5g"},
    "uid_base": 64200,
    "uid_end": 65534,
}
GIB = 1024**3


def load_filters():
    """Returns:
    The module ``filter_plugins/semaphore_capacity.py``.
    """
    spec = spec_from_file_location("semaphore_capacity_filters", str(FILTERS))
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def uid_files(count):
    """Args:
    count: how many other workspaces the server holds.

    Returns:
        The paths of their UID files.
    """
    return [f"/opt/semaphore/workspaces/ws-other-{n}/uid" for n in range(count)]


def host(**changed):
    """Args:
    changed: what differs from a server with room.

    Returns:
        The state of the stack host the filter reads.
    """
    return {
        "uid_files": uid_files(1),
        "runners": [],
        "pools": SAMPLE_POOL,
        "networks": LAB_NETWORKS,
        "memory": 8 * GIB,
        "disk": 40 * GIB,
        **changed,
    }


def opened_until_refused(filters, pools, networks):
    """Args:
    filters: the module of the filter.
    pools: the address pools of the engine.
    networks: the networks before the first workspace.

    Returns:
        How many workspaces the server takes one after another when each holds
        two of the networks Docker hands out in its own order.
    """
    held = list(networks)
    taken = {subnet for line in networks for subnet in line.split()[1:]}
    free = [subnet for subnet in DOCKER_NETWORKS if subnet not in taken]
    opened = 0
    rules = {**RULES, "limit": 1000}
    while not filters.semaphore_workspace_shortages(
        ALIAS, host(pools=pools, networks=held), rules
    ):
        held += [f"ws-{opened}_{n} {free.pop(0)}" for n in range(2)]
        opened += 1
    return opened


class TestWorkspaceShortages(unittest.TestCase):
    def setUp(self) -> None:
        self.filters = load_filters()

    def shortages(self, rules, **changed):
        return self.filters.semaphore_workspace_shortages(ALIAS, host(**changed), rules)

    def test_a_server_with_room_takes_the_workspace(self) -> None:
        self.assertEqual(self.shortages(RULES), [])

    def test_the_pools_docker_ships_end_where_the_measured_server_did(self) -> None:
        self.assertEqual(opened_until_refused(self.filters, "null", LAB_NETWORKS), 14)

    def test_the_pool_of_the_role_holds_more_than_the_limit_allows(self) -> None:
        free = self.filters.semaphore_free_networks(ROLE_POOL, LAB_NETWORKS)
        self.assertGreater(
            free // self.filters.NETWORKS_PER_WORKSPACE, WORKSPACES["limit"]
        )

    def test_a_subnet_holds_every_slot_of_the_pool_it_touches(self) -> None:
        free = self.filters.semaphore_free_networks
        self.assertEqual(free(SAMPLE_POOL, []), 4096)
        self.assertEqual(free(SAMPLE_POOL, ["small 10.208.4.128/28"]), 4095)
        self.assertEqual(free(SAMPLE_POOL, ["wide 10.208.4.0/22"]), 4092)
        self.assertEqual(free(SAMPLE_POOL, ["all 10.0.0.0/8"]), 0)
        self.assertEqual(
            free(SAMPLE_POOL, ["v6 fd00::/64", "own 192.168.3.0/24"]), 4096
        )

    def test_each_shortage_names_the_value_that_ends_it(self) -> None:
        cases = {
            "services.semaphore.workspaces.limit": {"uid_files": uid_files(3)},
            "NETWORK_DOCKER_ADDRESS_POOLS": {
                "pools": '[{"Base": "10.208.0.0/24", "Size": 24}]'
            },
            "services.semaphore.workspaces.reserve.memory": {"memory": GIB - 1},
            "services.semaphore.workspaces.reserve.disk": {"disk": 5 * GIB - 1},
        }
        for value, changed in cases.items():
            with self.subTest(value):
                (line,) = self.shortages(RULES, **changed)
                self.assertIn(value, line)

    def test_memory_a_tmpfs_holds_is_not_free(self) -> None:
        read = self.filters.semaphore_available_memory
        meminfo = "MemFree: 1024 kB\nMemAvailable: 2048 kB\nCached: 9999 kB\n"
        self.assertEqual(read(meminfo), 2 * 1024**2)

    def test_a_meminfo_without_the_available_memory_is_refused(self) -> None:
        with self.assertRaisesRegex(AnsibleFilterError, "MemAvailable"):
            self.filters.semaphore_available_memory("MemFree: 1024 kB\n")

    def test_the_reserve_holds_one_runner_at_its_limit(self) -> None:
        self.assertGreaterEqual(
            docker_to_bytes(WORKSPACES["reserve"]["memory"]),
            docker_to_bytes(WORKSPACES["runner"]["mem_limit"]),
        )

    def test_the_uids_of_the_runners_end_before_nobody(self) -> None:
        rules = {**RULES, "limit": 5000}
        self.assertEqual(self.shortages(rules, uid_files=uid_files(1333)), [])
        (line,) = self.shortages(rules, uid_files=uid_files(1334))
        self.assertIn("1334 UIDs", line)

    def test_an_open_workspace_converges_on_a_full_server(self) -> None:
        self.assertEqual(
            self.shortages(
                RULES,
                uid_files=[*uid_files(9), f"/opt/semaphore/workspaces/{ALIAS}/uid"],
                networks=[*LAB_NETWORKS, *OWN],
                memory=0,
                disk=0,
            ),
            [],
        )

    def test_a_restored_workspace_passes_before_it_has_its_uid(self) -> None:
        others = [f"ws-other-{n}" for n in range(9)]
        full = {"uid_files": [], "memory": 0, "disk": 0}
        self.assertEqual(self.shortages(RULES, runners=[*others, ALIAS], **full), [])
        self.assertIn(
            "9 other workspaces are open",
            self.shortages(RULES, runners=others, **full)[0],
        )

    def test_a_workspace_counts_once_however_it_is_known(self) -> None:
        both = [f"ws-other-{n}" for n in range(2)]
        found = self.shortages(RULES, uid_files=uid_files(2), runners=both)
        self.assertEqual(found, [])

    def test_a_workspace_left_without_a_network_still_needs_one(self) -> None:
        pool = '[{"Base": "10.208.8.0/23", "Size": 24}]'
        held = [*uid_files(9), f"/opt/semaphore/workspaces/{ALIAS}/uid"]
        other = "semaphore-ws-other_default 10.208.9.0/24"
        self.assertEqual(
            self.shortages(RULES, uid_files=held, pools=pool, networks=OWN[:1]), []
        )
        (line,) = self.shortages(
            RULES, uid_files=held, pools=pool, networks=[OWN[0], other]
        )
        self.assertIn("0 free networks and the workspace takes 1", line)

    def test_an_open_workspace_that_lost_its_networks_needs_no_reserve(self) -> None:
        held = [*uid_files(9), f"/opt/semaphore/workspaces/{ALIAS}/uid"]
        self.assertEqual(self.shortages(RULES, uid_files=held, memory=0, disk=0), [])

    def test_a_missing_value_stops_with_its_name(self) -> None:
        for name in RULES:
            with self.subTest(name), self.assertRaisesRegex(AnsibleFilterError, name):
                self.shortages({**RULES, name: None})


if __name__ == "__main__":
    unittest.main()
