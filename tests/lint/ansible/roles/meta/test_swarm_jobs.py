"""Every row a role runs as several jobs exists and keeps its tests.

Failure modes covered, in ``swarm.jobs`` of every ``meta/tests.yml``:

* an entry names no variant of the role, or names one twice;
* a number of jobs is not supported: beside the browser jobs of the row, two or
  three jobs share its deploys;
* ``swarm.browser_jobs`` or ``swarm.prune_floor_mib`` names a row that is not
  split, or a browser job moves a suite the row does not run, that another job
  of the same deploy holds, that spans both deploys, or that signs users in,
  or holds none of a role in this repository, so it could end up empty;
* a Playwright suite of the row reads ``DEPLOY_IS_UPDATE``, so it may read after
  the second deploy what it planted after the first, and its role does not say
  so with ``swarm.spans_deploys``;
* a setting of the ``swarm`` section has a name nothing reads, so its row would
  run as one job.
"""

from __future__ import annotations

import unittest
from collections import Counter
from typing import TYPE_CHECKING, Any

import yaml

from cli.meta.ci.matrix import deployed_rounds
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.github.variant.parts import (
    BROWSER_PARTS,
    PARTS,
    SHARES,
    declared_jobs,
    sign_in_roles,
    spanning_roles,
)
from utils.roles.applications.services.registry import (
    build_service_registry_from_roles_dir,
)
from utils.roles.applications.topics import provider_of
from utils.roles.custom import MANIFEST_FILE
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_TESTS, ROLE_FILE_META_VARIANTS

if TYPE_CHECKING:
    from collections.abc import Mapping

ROLES = PROJECT_ROOT / "roles"
FLAG = "DEPLOY_IS_UPDATE"
SETTINGS = {"jobs", "browser_jobs", "prune_floor_mib", "spans_deploys"}


def job_problems(
    declared: Mapping[Any, Any], variants: int, moved: Mapping[int, int]
) -> list[str]:
    """Args:
        declared: ``swarm.jobs`` of a role.
        variants: how many variants the role declares.
        moved: the number of browser jobs per variant of the same role.

    Returns:
        one line per entry that names no variant or no supported number of jobs.
    """
    return [
        f"variant {index!r} does not exist"
        for index in declared
        if type(index) is not int or not 0 <= index < variants
    ] + [
        f"variant {index!r} can not run as {jobs!r} jobs"
        for index, jobs in declared.items()
        if type(jobs) is not int or jobs - moved.get(index, 0) not in SHARES
    ]


def repeated_variants(text: str) -> list[str]:
    """Args:
        text: a ``meta/tests.yml``.

    Returns:
        one line per variant its ``swarm.jobs`` names twice, of which a loaded
        file shows the last alone.
    """
    node = yaml.compose(text, Loader=yaml.SafeLoader)
    for key in ("swarm", "jobs"):
        node = (
            {name.value: held for name, held in node.value}.get(key) if node else None
        )
    names = Counter(name.value for name, _ in node.value) if node else {}
    return [f"variant {name} is listed twice" for name, n in names.items() if n > 1]


def browser_problems(
    jobs: list[dict], movable: set[str], outside: set[str]
) -> list[str]:
    """Args:
        jobs: ``swarm.browser_jobs`` of one variant, its services resolved
            to roles.
        movable: the roles of the row whose browser suite a job may move.
        outside: the roles that live in a repository of their own.

    Returns:
        one line per job or suite that would lose or repeat a test.
    """
    held = [(job.get("after"), suite) for job in jobs for suite in job["suites"]]
    return [
        *(["more jobs than names for them"] if len(jobs) > len(BROWSER_PARTS) else []),
        *(
            f"job {index} may end up empty"
            for index, job in enumerate(jobs)
            if not movable.intersection(job["suites"])
        ),
        *(f"no deploy {after!r}" for after in {a for a, _ in held} - set(PARTS)),
        *(
            f"{suite} can not move"
            for suite in sorted({s for _, s in held} - movable - outside)
        ),
        *(
            f"{suite} runs twice after {after}"
            for after, suite in sorted({pair for pair in held if held.count(pair) > 1})
        ),
    ]


def movable_suites() -> set[str]:
    """Returns:
    The roles with a browser suite that neither spans both deploys nor signs
    users in.
    """
    suites = {
        path.relative_to(ROLES).parts[0]
        for path in ROLES.glob("*/templates/playwright.env.j2")
    }
    return suites - set(spanning_roles(suites)) - set(sign_in_roles(suites))


def two_deploy_suites() -> set[str]:
    """Returns:
    The roles whose Playwright suite reads :data:`FLAG`.
    """
    return {
        path.relative_to(ROLES).parts[0]
        for path in ROLES.glob("*/tests/e2e/playwright/**/*.js")
        if FLAG in read_text(str(path))
    }


class TestSwarmJobs(unittest.TestCase):
    def setUp(self) -> None:
        self.declared = {
            role.name: found
            for role in sorted(ROLES.iterdir())
            if role.is_dir() and (found := declared_jobs(role.name))
        }

    def test_every_entry_gives_one_variant_a_supported_number(self) -> None:
        self.assertTrue(self.declared)
        for role, declared in self.declared.items():
            with self.subTest(role=role):
                variants = load_yaml_any(
                    str(ROLES / role / ROLE_FILE_META_VARIANTS),
                    default_if_missing=[{}],
                )
                path = str(ROLES / role / ROLE_FILE_META_TESTS)
                rows = load_yaml_any(path)["swarm"].get("browser_jobs") or {}
                moved = {index: len(jobs) for index, jobs in rows.items()}
                self.assertEqual(
                    [
                        *job_problems(declared, len(variants), moved),
                        *repeated_variants(read_text(path)),
                    ],
                    [],
                )

    def test_every_setting_has_a_name_the_split_reads(self) -> None:
        for role in sorted(ROLES.iterdir()):
            path = str(role / ROLE_FILE_META_TESTS)
            swarm = load_yaml_any(path, default_if_missing={}).get("swarm") or {}
            with self.subTest(role=role.name):
                self.assertEqual(set(swarm) - SETTINGS, set())

    def test_every_browser_job_moves_suites_of_its_row_once(self) -> None:
        movable = movable_suites()
        registry = build_service_registry_from_roles_dir(ROLES)
        outside = {
            entity_name(name): name
            for name in load_yaml_any(str(PROJECT_ROOT / MANIFEST_FILE))
        }
        for role in sorted(ROLES.iterdir()):
            path = role / ROLE_FILE_META_TESTS
            swarm = load_yaml_any(str(path), default_if_missing={}).get("swarm") or {}
            rows = swarm.get("browser_jobs") or {}
            named = {*rows, *(swarm.get("prune_floor_mib") or {})}
            with self.subTest(role=role.name):
                self.assertLessEqual(named, set(self.declared.get(role.name, {})))
            for index, jobs in rows.items():
                with self.subTest(role=role.name, variant=index):
                    row = movable.intersection(deployed_rounds(role.name)[index])
                    resolved = [
                        {
                            **job,
                            "suites": [
                                provider_of(service, registry)
                                or outside.get(service, service)
                                for service in job["suites"]
                            ],
                        }
                        for job in jobs
                    ]
                    self.assertEqual(
                        browser_problems(resolved, row, set(outside.values())), []
                    )

    def test_a_browser_job_that_loses_or_repeats_a_suite_is_reported(self) -> None:
        def job(after: str, *suites: str) -> dict:
            return {"after": after, "suites": list(suites)}

        self.assertEqual(
            browser_problems(
                [job("first", "a"), job("second", "a", "far")], {"a"}, {"far"}
            ),
            [],
        )
        self.assertEqual(
            browser_problems(
                [
                    job("second", "a", "typo"),
                    job("second", "a"),
                    job("third", "a"),
                    job("first", "far"),
                ],
                {"a"},
                {"far"},
            ),
            [
                "more jobs than names for them",
                "job 3 may end up empty",
                "no deploy 'third'",
                "typo can not move",
                "a runs twice after second",
            ],
        )

    def test_a_suite_that_tells_the_deploys_apart_says_so(self) -> None:
        suites = two_deploy_suites()
        self.assertTrue(suites)
        for role, declared in self.declared.items():
            for index in declared:
                with self.subTest(role=role, variant=index):
                    reading = suites.intersection(deployed_rounds(role)[index])
                    self.assertEqual(reading - set(spanning_roles(reading)), set())

    def test_an_unknown_variant_and_an_unsupported_number_are_reported(self) -> None:
        self.assertEqual(job_problems({0: 2, 1: 3, 2: 6}, 3, {2: 3}), [])
        self.assertEqual(
            job_problems({3: 2, "1": 2}, 3, {}),
            ["variant 3 does not exist", "variant '1' does not exist"],
        )
        for jobs, moved in ((1, 0), (4, 0), (4, 3), (7, 3), ("2", 0), (True, 0)):
            with self.subTest(jobs=jobs, moved=moved):
                self.assertEqual(
                    job_problems({0: jobs}, 1, {0: moved}),
                    [f"variant 0 can not run as {jobs!r} jobs"],
                )

    def test_a_variant_that_stands_twice_is_reported(self) -> None:
        self.assertEqual(
            repeated_variants("swarm:\n  jobs:\n    0: 2\n    1: 2\n    0: 3\n"),
            ["variant 0 is listed twice"],
        )
        for text in ("", "swarm:\n", "cli: {}\n", "swarm: {jobs: {0: 2, 1: 2}}\n"):
            with self.subTest(text=text):
                self.assertEqual(repeated_variants(text), [])


if __name__ == "__main__":
    unittest.main()
