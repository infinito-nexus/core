# covers: roles/sys-sysctl/** tests/unit/*/roles/sys-sysctl/** utils/** group_vars/** plugins/** library/** templates/** roles/svc-db-elasticsearch/tasks/00_core.yml roles/svc-db-elasticsearch/vars/main.yml roles/svc-net-wireguard/tasks/00_core.yml roles/svc-net-wireguard/vars/main.yml roles/svc-runner/tasks/00_core.yml roles/svc-runner/vars/main.yml roles/web-app-magento/tasks/utils/stack/stage.yml roles/web-app-magento/vars/main.yml roles/web-app-shopware/tasks/utils/stack/stage.yml roles/web-app-shopware/vars/main.yml roles/web-app-wazuh/tasks/00_core.yml roles/web-app-wazuh/vars/main.yml roles/web-app-zammad/tasks/00_core.yml roles/web-app-zammad/vars/main.yml
"""Contract of the sys-sysctl consumers: the parameters, container behaviour
and drop-in each migrated role hands over equal what its old tasks applied,
and each carries a negative control that proves its checker can fail."""

import unittest

from ._helpers import (
    ADDED_PARAMETERS,
    CONSUMER_PREFIX,
    HANDED,
    MAP_COUNT_FLOOR,
    MAP_COUNT_KEY,
    OLD_CONSUMERS,
    SEARCH_ENGINE_CONSUMERS,
    _consumer_effect,
    _consumer_vars,
    _differences,
    _env,
    _map_count_floor_met,
    _render,
    _sysctl_includes,
)


class TestConsumers(unittest.TestCase):
    def test_effective_parameters_match_the_old_tasks(self):
        for role, old in OLD_CONSUMERS.items():
            expected = dict(
                old, parameters={**old["parameters"], **ADDED_PARAMETERS.get(role, {})}
            )
            with self.subTest(role=role):
                self.assertEqual(_differences(role, expected), [])

    def test_runner_host_keeps_the_map_count_the_container_leak_provided(self):
        _parameters, dropin, _retired, applied_host = _consumer_effect(
            "svc-runner", False
        )
        _p, _d, _r, applied_container = _consumer_effect("svc-runner", True)
        self.assertEqual(applied_host["vm.max_map_count"], "262144")
        self.assertEqual(dropin, "/etc/sysctl.d/99-runner.conf")
        self.assertNotIn("vm.max_map_count", applied_container)

    def test_negative_control_the_old_runner_set_lacks_the_map_count(self):
        self.assertNotIn("vm.max_map_count", OLD_CONSUMERS["svc-runner"]["parameters"])
        self.assertIn(
            "host values", _differences("svc-runner", OLD_CONSUMERS["svc-runner"])
        )

    def test_negative_control_a_drifted_value_is_flagged(self):
        old = dict(
            OLD_CONSUMERS["web-app-wazuh"], parameters={"vm.max_map_count": "65530"}
        )
        self.assertIn("host values", _differences("web-app-wazuh", old))

    def test_negative_control_a_changed_container_behaviour_is_flagged(self):
        old = dict(OLD_CONSUMERS["svc-net-wireguard"], in_container={})
        self.assertIn("container behaviour", _differences("svc-net-wireguard", old))

    def test_consumers_hand_their_parameters_to_sys_sysctl(self):
        env = _env()
        for role, prefix in CONSUMER_PREFIX.items():
            raw = _consumer_vars(role)
            with self.subTest(role=role):
                (handed,) = _sysctl_includes(role)
                self.assertLessEqual(
                    {"sys_sysctl_owner", "sys_sysctl_parameters"}, set(handed)
                )
                self.assertEqual(
                    {key: _render(value, raw, env) for key, value in handed.items()},
                    {key: raw[f"{prefix}_SYSCTL_{HANDED[key]}"] for key in handed},
                )

    def test_search_engines_raise_the_map_count_in_their_own_dropin(self):
        for role, expected_dropin in SEARCH_ENGINE_CONSUMERS.items():
            parameters, dropin, retired, applied_host = _consumer_effect(role, False)
            _p, _d, _r, applied_container = _consumer_effect(role, True)
            with self.subTest(role=role):
                self.assertEqual(parameters, {MAP_COUNT_KEY: str(MAP_COUNT_FLOOR)})
                self.assertTrue(_map_count_floor_met(applied_host))
                self.assertEqual(dropin, expected_dropin)
                self.assertEqual(retired, [])
                self.assertEqual(applied_container, {})

    def test_negative_control_a_missing_or_low_map_count_is_flagged(self):
        self.assertFalse(_map_count_floor_met({}))
        self.assertFalse(_map_count_floor_met({MAP_COUNT_KEY: "65530"}))


if __name__ == "__main__":
    unittest.main()
