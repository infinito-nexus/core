import importlib.util
import unittest

from utils import PROJECT_ROOT

_spec = importlib.util.spec_from_file_location(
    "wazuh_cli", PROJECT_ROOT / "roles/web-app-wazuh/filter_plugins/wazuh_cli.py"
)
module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(module)


class TestWazuhCli(unittest.TestCase):
    def test_flags_quote_every_value_of_a_list_or_a_mapping(self):
        self.assertEqual(
            module.wazuh_flags(["type=bind,source=/a b"], "--mount"),
            "--mount 'type=bind,source=/a b'",
        )
        self.assertEqual(
            module.wazuh_flags({"A": "1", "B": "x y"}, "--env"),
            "--env A=1 --env 'B=x y'",
        )

    def test_logtest_lines_get_their_prefix_and_stay_one_argument_each(self):
        self.assertEqual(
            module.wazuh_logtest_lines(["a b", "it's"], "Oct 17 m p[1]: "),
            "'Oct 17 m p[1]: a b' 'Oct 17 m p[1]: it'\"'\"'s'",
        )

    def test_sample_failures_name_role_rule_and_output(self):
        failures = module.wazuh_sample_failures(
            [
                {
                    "item": {
                        "role": "r",
                        "rule": 1,
                        "level": 3,
                        "lines": ["x"],
                        "decoder": "d",
                    },
                    "stdout": "o",
                },
                {
                    "item": {"role": "r", "rule": 2, "level": 5, "line": "y"},
                    "stdout": "p",
                },
            ]
        )
        self.assertEqual(
            failures,
            [
                "Role r: sample ['x'] expected rule 1 at level 3 with decoder d. wazuh-logtest output: o",
                "Role r: sample y expected rule 2 at level 5. wazuh-logtest output: p",
            ],
        )


if __name__ == "__main__":
    unittest.main()
