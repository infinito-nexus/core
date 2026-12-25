# covers: roles/web-app-semaphore/meta/tests.yml roles/web-app-semaphore/meta/variants.yml
from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_TESTS, ROLE_FILE_META_VARIANTS

ROLE = PROJECT_ROOT / "roles" / "web-app-semaphore"


def shared_partner_variants(variants: list[dict], workers: list[int]) -> list[int]:
    """Args:
        variants: the test matrix of the role.
        workers: ``playwright.parallel``, the roles each variant tests at once.

    Returns:
        Every variant that lists a partner suite and tests roles side by side.
    """
    return [
        index
        for index, variant in enumerate(variants)
        if workers[index] != 1
        and any(
            suite.startswith("partners-")
            for suite in variant["services"]
            .get("semaphore", {})
            .get("workspaces", {})
            .get("suites", [])
        )
    ]


def _variant(*suites: str) -> dict:
    return {"services": {"semaphore": {"workspaces": {"suites": list(suites)}}}}


class TestWorkspaceParts(unittest.TestCase):
    def test_a_variant_with_a_partner_suite_tests_one_role_at_a_time(self) -> None:
        tests = load_yaml_any(str(ROLE / ROLE_FILE_META_TESTS))
        variants = load_yaml_any(str(ROLE / ROLE_FILE_META_VARIANTS))
        self.assertEqual(
            shared_partner_variants(variants, tests["playwright"]["parallel"]), []
        )

    def test_only_partner_suites_side_by_side_are_reported(self) -> None:
        variants = [
            _variant("partners-a"),
            _variant("core", "partners-b"),
            _variant("core"),
            {"services": {}},
        ]
        self.assertEqual(shared_partner_variants(variants, [1, 2, 2, 2]), [1])


if __name__ == "__main__":
    unittest.main()
