"""Every row a role runs as two jobs exists and keeps its tests.

Failure modes covered, in ``swarm.two_jobs`` of every ``meta/tests.yml``:

* an entry names no variant of the role, or names one twice;
* ``swarm.third_job`` names a row that is not split, or one twice;
* a Playwright suite of the row reads ``DEPLOY_IS_UPDATE``, so it may read after
  the second deploy what it planted after the first, and its role does not say
  so with ``swarm.spans_deploys``.
"""

from __future__ import annotations

import unittest

from cli.meta.ci.matrix import deployed_rounds
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.github.variant.parts import (
    declared_variants,
    spanning_roles,
    third_job_variants,
)
from utils.roles.mapping import ROLE_FILE_META_VARIANTS

ROLES = PROJECT_ROOT / "roles"
FLAG = "DEPLOY_IS_UPDATE"


def list_problems(declared: list[int], variants: int) -> list[str]:
    """Args:
        declared: ``swarm.two_jobs`` of a role.
        variants: how many variants the role declares.

    Returns:
        one line per entry that names no variant or repeats one.
    """
    return [
        f"variant {index!r} does not exist"
        for index in declared
        if type(index) is not int or not 0 <= index < variants
    ] + [
        f"variant {index} is listed twice"
        for index in sorted({i for i in declared if declared.count(i) > 1})
    ]


def third_problems(third: list[int], declared: list[int]) -> list[str]:
    """Args:
        third: ``swarm.third_job`` of a role.
        declared: ``swarm.two_jobs`` of the same role.

    Returns:
        one line per entry that names no split variant or repeats one.
    """
    return [
        f"variant {index!r} is not split"
        for index in third
        if type(index) is not int or index not in declared
    ] + [
        f"variant {index} is listed twice"
        for index in sorted({i for i in third if third.count(i) > 1})
    ]


def two_deploy_suites() -> set[str]:
    """Returns:
    The roles whose Playwright suite reads :data:`FLAG`.
    """
    return {
        path.relative_to(ROLES).parts[0]
        for path in ROLES.glob("*/tests/e2e/playwright/**/*.js")
        if FLAG in read_text(str(path))
    }


class TestTwoJobs(unittest.TestCase):
    def setUp(self) -> None:
        self.declared = {
            role.name: found
            for role in sorted(ROLES.iterdir())
            if role.is_dir() and (found := declared_variants(role.name))
        }

    def test_every_entry_names_one_variant_of_its_role(self) -> None:
        for role, declared in self.declared.items():
            with self.subTest(role=role):
                variants = load_yaml_any(
                    str(ROLES / role / ROLE_FILE_META_VARIANTS),
                    default_if_missing=[{}],
                )
                self.assertEqual(list_problems(declared, len(variants)), [])

    def test_every_third_job_belongs_to_a_split_row(self) -> None:
        for role in sorted(ROLES.iterdir()):
            if role.is_dir() and (third := third_job_variants(role.name)):
                with self.subTest(role=role.name):
                    self.assertEqual(
                        third_problems(third, self.declared.get(role.name, [])), []
                    )

    def test_a_third_job_without_a_split_or_repeated_is_reported(self) -> None:
        self.assertEqual(third_problems([1], [0, 1]), [])
        self.assertEqual(
            third_problems([2, 1, 1], [0, 1]),
            ["variant 2 is not split", "variant 1 is listed twice"],
        )

    def test_a_suite_that_tells_the_deploys_apart_says_so(self) -> None:
        suites = two_deploy_suites()
        self.assertTrue(suites)
        for role, declared in self.declared.items():
            for index in declared:
                with self.subTest(role=role, variant=index):
                    reading = suites.intersection(deployed_rounds(role)[index])
                    self.assertEqual(reading - set(spanning_roles(reading)), set())

    def test_an_unknown_and_a_repeated_entry_are_reported(self) -> None:
        self.assertEqual(list_problems([0, 2], 3), [])
        self.assertEqual(
            list_problems([3, "1", 0, 0], 3),
            [
                "variant 3 does not exist",
                "variant '1' does not exist",
                "variant 0 is listed twice",
            ],
        )


if __name__ == "__main__":
    unittest.main()
