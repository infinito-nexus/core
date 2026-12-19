import importlib
import unittest

from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN

_unit = importlib.import_module(
    "tests.unit.python.plugins.action.test_cloudflare_records_converged"
)
ROLE = _unit.ROLE


class TestApplyDefaultsMatchThePlugin(unittest.TestCase):
    def test_the_first_attempt_queues_only_what_the_plugin_left_pending(self):
        tasks = load_yaml_any(str(ROLE / ROLE_FILE_TASKS_MAIN))
        names = [t.get("name") for t in tasks]
        check = next(t for t in tasks if "cloudflare_records_converged" in t)
        queue = next(
            t for t in tasks if "_cf_pending" in t.get("ansible.builtin.set_fact", {})
        )

        self.assertEqual(check["register"], "_cf_converged")
        self.assertEqual(
            queue["ansible.builtin.set_fact"]["_cf_pending"],
            "{{ _cf_converged.pending }}",
        )
        self.assertLess(names.index(check["name"]), names.index(queue["name"]))


if __name__ == "__main__":
    unittest.main()
