from __future__ import annotations

import unittest

from utils import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.manager.value_generator import ValueGenerator
from utils.roles.mapping import ROLE_FILE_META_SECRETS

PLAIN = "plain"


def algorithms(branch: object) -> set[str]:
    """
    Args:
        branch: a part of a role's credentials schema.

    Returns:
        Every algorithm its entries name.
    """
    if not isinstance(branch, dict):
        return set()
    named = {branch["algorithm"]} if isinstance(branch.get("algorithm"), str) else set()
    return named.union(*(algorithms(value) for value in branch.values()))


class TestSecretAlgorithms(unittest.TestCase):
    def test_the_generator_knows_every_algorithm_a_role_names(self) -> None:
        named: dict[str, str] = {}
        for schema in sorted(
            (PROJECT_ROOT / "roles").glob(f"*/{ROLE_FILE_META_SECRETS}")
        ):
            for algorithm in algorithms(load_yaml_any(str(schema))):
                named.setdefault(algorithm, schema.parts[-3])
        self.assertIn("alphanumeric", named)
        for algorithm, role in named.items():
            if algorithm != PLAIN:
                with self.subTest(algorithm=algorithm, role=role):
                    self.assertTrue(ValueGenerator().generate_value(algorithm))


if __name__ == "__main__":
    unittest.main()
