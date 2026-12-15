from __future__ import annotations

import ast
import re
import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any
from utils.domains.served import ILLEGAL_LABELS, MEMBER_LABEL, MEMBER_LABEL_MAX

MANAGER_OPS = (
    PROJECT_ROOT / "roles" / "web-app-wordpress" / "tasks" / "07_manager_ops.yml"
)
MAPPER = (
    PROJECT_ROOT
    / "roles"
    / "web-app-wordpress"
    / "files"
    / "mu-plugins"
    / "infinito-oidc-rbac-mapper.php"
)


def _php_constant(name: str) -> str:
    found = re.search(rf"^const {name} = (.+);$", read_text(str(MAPPER)), re.MULTILINE)
    if found is None:
        raise AssertionError(f"the mapper declares no constant {name}")
    return found.group(1)


class TestSiteOwnerTaskOrder(unittest.TestCase):
    def test_the_deploy_reserves_sites_after_installing_the_mapper(self):
        includes = [
            task.get("include_tasks") for task in load_yaml_any(str(MANAGER_OPS))
        ]
        self.assertLess(
            includes.index("04_mu_plugins.yml"), includes.index("05_site_owners.yml")
        )


class TestMemberLabelParity(unittest.TestCase):
    def test_the_mapper_applies_the_member_label_rule_of_the_deploy(self):
        self.assertEqual(
            f"'/^(?:{MEMBER_LABEL.pattern})$/'",
            _php_constant(
                "INFINITO_RBAC_MEMBER_LABEL"  # nocheck: PHP constant of the mapper mu-plugin, not an env key
            ),
        )
        self.assertEqual(
            MEMBER_LABEL_MAX,
            int(
                _php_constant(
                    "INFINITO_RBAC_MEMBER_LABEL_MAX"  # nocheck: PHP constant of the mapper mu-plugin, not an env key
                )
            ),
        )
        illegal = _php_constant(
            "INFINITO_RBAC_ILLEGAL_LABELS"  # nocheck: PHP constant of the mapper mu-plugin, not an env key
        )
        self.assertEqual(
            ILLEGAL_LABELS,
            frozenset(ast.literal_eval(illegal.removeprefix("array"))),
        )


if __name__ == "__main__":
    unittest.main()
