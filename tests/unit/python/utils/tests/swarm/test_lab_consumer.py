# covers: utils/tests/swarm/lab_consumer.py meta/lifecycle.yml
from __future__ import annotations

import unittest
import unittest.mock

from utils.tests.swarm import lab_consumer as mod

REGISTRY = {
    "postgres": {"role": "svc-db-postgres"},
    "sso": {"role": "web-app-keycloak"},
}


class TestWithoutOptionalCodeploys(unittest.TestCase):
    def test_group_gated_flags_turn_off_and_hard_flags_stay(self):
        apps = {
            "web-app-a": {
                "services": {
                    "postgres": {"enabled": True, "shared": True},
                    "sso": {"enabled": "{{ 'web-app-keycloak' in group_names }}"},
                    "etcd": {
                        "enabled": "{{ lookup('db_instances', 'x').form == 'ha' }}"
                    },
                }
            }
        }
        services = mod.without_optional_codeploys(apps)["web-app-a"]["services"]
        self.assertIs(services["postgres"]["enabled"], True)
        self.assertIs(services["sso"]["enabled"], False)
        self.assertIn("db_instances", services["etcd"]["enabled"])
        self.assertIsInstance(apps["web-app-a"]["services"]["sso"]["enabled"], str)


class TestLightestConsumer(unittest.TestCase):
    def _pick(self, apps, has_suite=lambda role: True):
        with (
            unittest.mock.patch.object(
                mod,
                "applications_if_group_and_all_deps",
                side_effect=lambda applications, roles, **_: list(roles),
            ),
            unittest.mock.patch(
                "pathlib.Path.is_file",
                autospec=True,
                side_effect=lambda path: has_suite(path.parts[-3]),
            ),
        ):
            return mod.lightest_consumer(
                "svc-db-postgres", apps, REGISTRY, blocked=set()
            )

    def test_smallest_own_memory_wins(self):
        apps = {
            "web-app-big": {
                "services": {
                    "postgres": {"enabled": True},
                    "big": {"lifecycle": "beta", "mem_reservation": "2g"},
                }
            },
            "web-app-small": {
                "services": {
                    "postgres": {"enabled": True},
                    "small": {"lifecycle": "beta", "mem_reservation": "128m"},
                }
            },
        }
        self.assertEqual(self._pick(apps), "web-app-small")

    def test_provider_containers_do_not_count_against_a_consumer(self):
        apps = {
            "web-app-a": {
                "services": {
                    "postgres": {"enabled": True, "mem_reservation": "8g"},
                    "a": {"lifecycle": "beta", "mem_reservation": "128m"},
                }
            },
            "web-app-b": {
                "services": {
                    "postgres": {"enabled": True},
                    "b": {"lifecycle": "beta", "mem_reservation": "512m"},
                }
            },
        }
        self.assertEqual(self._pick(apps), "web-app-a")

    def test_gated_or_untested_consumers_are_skipped(self):
        apps = {
            "web-app-gated": {
                "services": {
                    "postgres": {"enabled": "{{ 'x' in group_names }}"},
                    "gated": {"lifecycle": "beta"},
                }
            },
            "web-app-untested": {
                "services": {
                    "postgres": {"enabled": True},
                    "untested": {"lifecycle": "beta"},
                }
            },
        }
        self.assertIsNone(
            self._pick(apps, has_suite=lambda role: role != "web-app-untested")
        )

    def test_a_role_ci_never_deploys_is_skipped(self):
        apps = {
            f"web-app-{name}": {
                "services": {
                    "postgres": {"enabled": True},
                    name: {"lifecycle": lifecycle, "mem_reservation": memory},
                }
            }
            for name, lifecycle, memory in (
                ("retired", "eol", "64m"),
                ("current", "beta", "512m"),
            )
        }
        self.assertEqual(self._pick(apps), "web-app-current")


if __name__ == "__main__":
    unittest.main()
