# covers: plugins/filter/swarm/gwbridge_action.py
import unittest

from ansible.errors import AnsibleFilterError

from plugins.filter.swarm.gwbridge_action import FilterModule, swarm_gwbridge_action


class TestSwarmGwbridgeAction(unittest.TestCase):
    def test_the_filter_is_registered(self):
        self.assertEqual(set(FilterModule().filters()), {"swarm_gwbridge_action"})

    def test_the_probe_is_stripped(self):
        self.assertEqual(swarm_gwbridge_action("false\n", True), "replace")
        self.assertEqual(swarm_gwbridge_action("", True), "create")
        self.assertEqual(swarm_gwbridge_action("true", False), "replace")
        self.assertEqual(swarm_gwbridge_action("false", False), "")

    def test_an_unknown_probe_is_a_filter_error(self):
        with self.assertRaisesRegex(AnsibleFilterError, "^swarm_gwbridge_action"):
            swarm_gwbridge_action("maybe", True)

    def test_a_string_flag_is_a_filter_error(self):
        with self.assertRaisesRegex(AnsibleFilterError, "must be a boolean"):
            swarm_gwbridge_action("", "True")


if __name__ == "__main__":
    unittest.main()
