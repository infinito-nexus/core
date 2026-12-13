import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

RULES_FILE = PROJECT_ROOT / "group_vars/all/22_logging.yml"


class TestSharedRedactionRules(unittest.TestCase):
    def test_rule_names_are_unique(self) -> None:
        rules = load_yaml_any(str(RULES_FILE))["LOG_REDACTION_RULES"]
        names = [rule["name"] for rule in rules]
        self.assertTrue(names)
        self.assertEqual(len(names), len(set(names)))


if __name__ == "__main__":
    unittest.main()
