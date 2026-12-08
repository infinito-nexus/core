import unittest

from utils.preflight.migration import migration_stacks

COMPOSITIONS = "/opt/compose"
ENTITIES = ["matomo", "postgres"]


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


if __name__ == "__main__":
    unittest.main()
