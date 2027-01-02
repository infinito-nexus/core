# covers: utils/preflight/migration.py
import unittest

from utils.preflight.migration import (
    kept_networks,
    migration_stacks,
    stack_containers,
    swarm_borrowed_networks,
    swarm_gateway_plan,
    swarm_migration_stacks,
    swarm_networks,
)

COMPOSITIONS = "/opt/compose"
ENTITIES = ["matomo", "postgres"]


def _service(name, stack, *targets):
    labels = {"com.docker.stack.namespace": stack} if stack else {}
    return {
        "Spec": {
            "Name": name,
            "Labels": labels,
            "TaskTemplate": {"Networks": [{"Target": target} for target in targets]},
        }
    }


NETWORKS = [
    {"Name": "matomo", "Id": "id-matomo", "Scope": "swarm"},
    {"Name": "postgres", "Id": "id-postgres", "Scope": "swarm"},
    {"Name": "ingress", "Id": "id-ingress", "Scope": "swarm"},
    {"Name": "litellm", "Id": "id-litellm", "Scope": "local"},
    {"Name": "bridge", "Id": "id-bridge", "Scope": "local"},
]


class TestMigrationStacks(unittest.TestCase):
    def test_the_working_dirs_below_the_compositions_are_the_stacks(self):
        listings = {
            "postgres": [
                "postgres\t/opt/compose/postgres",
                "matomo\t/opt/compose/matomo",
            ],
            "matomo": ["matomo\t/opt/compose/matomo"],
        }
        self.assertEqual(
            migration_stacks(listings, COMPOSITIONS, ENTITIES),
            {
                "stacks": ["/opt/compose/matomo", "/opt/compose/postgres"],
                "stranded": [],
                "strangers": [],
            },
        )

    def test_a_network_without_containers_plans_nothing(self):
        self.assertEqual(
            migration_stacks({"matomo": []}, COMPOSITIONS, ENTITIES),
            {"stacks": [], "stranded": [], "strangers": []},
        )

    def test_a_container_outside_compose_is_a_stranger(self):
        listings = {"matomo": ["probe\t", "matomo\t/opt/compose/matomo"]}
        self.assertEqual(
            migration_stacks(listings, COMPOSITIONS, ENTITIES),
            {
                "stacks": ["/opt/compose/matomo"],
                "stranded": [],
                "strangers": ["container 'probe' on network 'matomo'"],
            },
        )

    def test_a_compose_project_elsewhere_is_a_stranger(self):
        listings = {"matomo": ["tools\t/srv/tools", "deep\t/opt/compose/matomo/nested"]}
        self.assertEqual(
            migration_stacks(listings, COMPOSITIONS, ENTITIES)["strangers"],
            [
                "container 'tools' on network 'matomo'",
                "container 'deep' on network 'matomo'",
            ],
        )

    def test_a_trailing_slash_on_the_compositions_still_matches(self):
        listings = {"matomo": ["matomo\t/opt/compose/matomo"]}
        self.assertEqual(
            migration_stacks(listings, "/opt/compose/", ENTITIES)["stacks"],
            ["/opt/compose/matomo"],
        )

    def test_a_stack_whose_entity_the_deploy_leaves_out_is_stranded(self):
        listings = {
            "postgres": [
                "postgres\t/opt/compose/postgres",
                "nextcloud\t/opt/compose/nextcloud",
                "gitea\t/opt/compose/gitea",
            ]
        }
        plan = migration_stacks(listings, COMPOSITIONS, ENTITIES)
        self.assertEqual(
            plan["stranded"], ["/opt/compose/gitea", "/opt/compose/nextcloud"]
        )
        self.assertEqual(plan["strangers"], [])

    def test_a_swarm_task_is_left_to_the_swarm_plan(self):
        listings = {
            "matomo": [
                "matomo_matomo.1.x\t\tmatomo",
                "discourse\t/opt/compose/discourse\t",
                "probe\t\t",
            ]
        }
        self.assertEqual(
            migration_stacks(listings, COMPOSITIONS, ["discourse"]),
            {
                "stacks": ["/opt/compose/discourse"],
                "stranded": [],
                "strangers": ["container 'probe' on network 'matomo'"],
            },
        )


class TestKeptNetworks(unittest.TestCase):
    def test_a_borrowed_network_moves_unless_another_stack_needs_it(self):
        listings = {
            "baserow": ["matomo\t/opt/compose/matomo"],
            "empty": [],
            "gitea": ["matomo\t/opt/compose/matomo", "gitea\t/opt/compose/gitea"],
            "mail": ["probe\t"],
            "postgres": ["gitea\t/opt/compose/gitea"],
        }
        self.assertEqual(
            kept_networks(
                listings,
                COMPOSITIONS,
                ENTITIES,
                ["baserow", "empty", "mail", "gitea"],
            ),
            ["gitea", "mail"],
        )


class TestStackContainers(unittest.TestCase):
    def test_only_the_stopped_stacks_are_listed_oldest_first(self):
        lines = ["app\t/opt/compose/matomo", "probe\t", "db\t/opt/compose/matomo"]
        self.assertEqual(
            stack_containers(lines, ["/opt/compose/matomo"]), ["db", "app"]
        )


class TestSwarmBorrowedNetworks(unittest.TestCase):
    def test_a_borrowed_swarm_network_moves_unless_another_stack_needs_it(self):
        services = [
            _service("matomo_app", "matomo", "id-matomo", "id-postgres"),
            _service("gitea_app", "gitea", "id-postgres"),
        ]
        self.assertEqual(
            swarm_borrowed_networks(
                services, NETWORKS, ["litellm", "postgres", "matomo"], ENTITIES
            ),
            ["matomo"],
        )


class TestSwarmNetworks(unittest.TestCase):
    def test_a_network_the_host_does_not_hold_is_left_out(self):
        self.assertEqual(
            swarm_networks(NETWORKS, ["gitea"], False),
            {"emptied": [], "local": [], "swarm": []},
        )

    def test_a_host_keeping_its_bridge_empties_only_the_moved_networks(self):
        self.assertEqual(
            swarm_networks(NETWORKS, ["litellm", "matomo"], False),
            {
                "emptied": ["litellm", "matomo"],
                "local": ["litellm"],
                "swarm": ["matomo"],
            },
        )

    def test_a_host_replacing_its_bridge_empties_every_swarm_network(self):
        self.assertEqual(
            swarm_networks(NETWORKS, ["litellm"], True),
            {
                "emptied": ["ingress", "litellm", "matomo", "postgres"],
                "local": ["litellm"],
                "swarm": [],
            },
        )

    def test_nothing_moved_and_the_bridge_kept_empties_nothing(self):
        self.assertEqual(
            swarm_networks(NETWORKS, [], False),
            {"emptied": [], "local": [], "swarm": []},
        )


class TestSwarmMigrationStacks(unittest.TestCase):
    def test_a_service_on_a_moved_network_stops_its_whole_stack(self):
        services = [
            _service("matomo_app", "matomo", "id-matomo", "id-postgres"),
            _service("matomo_cron", "matomo", "id-matomo"),
            _service("postgres_db", "postgres", "id-postgres"),
        ]
        self.assertEqual(
            swarm_migration_stacks(services, NETWORKS, ["matomo"], False, ENTITIES),
            {
                "stacks": ["matomo"],
                "services": ["matomo_app", "matomo_cron"],
                "stranded": [],
                "strangers": [],
            },
        )

    def test_a_target_given_by_name_matches_too(self):
        services = [_service("postgres_db", "postgres", "postgres")]
        self.assertEqual(
            swarm_migration_stacks(services, NETWORKS, ["postgres"], False, ENTITIES)[
                "services"
            ],
            ["postgres_db"],
        )

    def test_a_service_off_the_moved_networks_keeps_running(self):
        services = [_service("postgres_db", "postgres", "id-postgres")]
        self.assertEqual(
            swarm_migration_stacks(services, NETWORKS, ["matomo"], False, ENTITIES),
            {"stacks": [], "services": [], "stranded": [], "strangers": []},
        )

    def test_a_bridge_replacement_stops_every_stack(self):
        services = [
            _service("matomo_app", "matomo", "id-matomo"),
            _service("postgres_db", "postgres", "id-postgres"),
        ]
        self.assertEqual(
            swarm_migration_stacks(services, NETWORKS, [], True, ENTITIES),
            {
                "stacks": ["matomo", "postgres"],
                "services": ["matomo_app", "postgres_db"],
                "stranded": [],
                "strangers": [],
            },
        )

    def test_a_service_outside_every_stack_on_a_moved_network_is_a_stranger(self):
        services = [_service("realm-import", "", "id-matomo")]
        self.assertEqual(
            swarm_migration_stacks(services, NETWORKS, ["matomo"], False, ENTITIES)[
                "strangers"
            ],
            ["service 'realm-import' on a moved network"],
        )

    def test_a_service_outside_every_stack_blocks_a_bridge_replacement(self):
        services = [_service("one-off", "")]
        self.assertEqual(
            swarm_migration_stacks(services, NETWORKS, [], True, ENTITIES)["strangers"],
            ["service 'one-off' outside every stack"],
        )

    def test_a_stack_the_deploy_leaves_out_is_stranded(self):
        services = [
            _service("gitea_app", "gitea", "id-postgres"),
            _service("postgres_db", "postgres", "id-postgres"),
        ]
        plan = swarm_migration_stacks(services, NETWORKS, ["postgres"], False, ENTITIES)
        self.assertEqual(plan["stacks"], ["gitea", "postgres"])
        self.assertEqual(plan["stranded"], ["gitea"])


class TestSwarmGatewayPlan(unittest.TestCase):
    def test_standard_replaces_ipv4_bridges_and_creates_missing_ones(self):
        probes = {"manager": "false", "worker-1": "", "worker-2": "true"}
        self.assertEqual(
            swarm_gateway_plan(probes, True),
            {"remove": ["manager"], "create": ["manager", "worker-1"]},
        )

    def test_legacy_removes_dual_stack_bridges_and_creates_none(self):
        probes = {"manager": "true", "worker-1": "false", "worker-2": ""}
        self.assertEqual(
            swarm_gateway_plan(probes, False),
            {"remove": ["manager"], "create": []},
        )

    def test_matching_bridges_need_nothing(self):
        self.assertEqual(
            swarm_gateway_plan({"manager": "true", "worker": "true"}, True),
            {"remove": [], "create": []},
        )

    def test_a_node_that_did_not_probe_is_refused(self):
        with self.assertRaisesRegex(ValueError, "worker-2 did not probe"):
            swarm_gateway_plan({"manager": "true", "worker-2": None}, True)

    def test_an_unknown_probe_names_its_node(self):
        with self.assertRaisesRegex(ValueError, "^worker: unexpected"):
            swarm_gateway_plan({"manager": "true", "worker": "maybe"}, True)


if __name__ == "__main__":
    unittest.main()
