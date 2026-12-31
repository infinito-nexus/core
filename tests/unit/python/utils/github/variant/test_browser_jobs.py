# covers: roles/**
from __future__ import annotations

import unittest
import unittest.mock as mock

from cli.administration.deploy.dedicated.switches import switched_off
from utils.github.variant import axes, parts
from utils.tests.swarm import deploy

APP = "web-app-heavy"
SIGN_IN = "web-app-sign-in"
SUITES = (SIGN_IN, APP, "web-app-a", "web-app-b", "web-app-c")
DEPLOYS = (parts.FIRST, parts.SECOND)
KINDS = {
    "cli": "DEPLOY_RUNS_CLI_TESTS",
    "detached": "DEPLOY_RUNS_DETACHED_SERVICES",
}
SWARM = {
    "jobs": {1: 6},
    "browser_jobs": {
        1: [
            {"after": "first", "suites": ["a"]},
            {"after": "second", "suites": ["a", "b"]},
            {"after": "second", "suites": ["c"]},
        ]
    },
    "prune_floor_mib": {1: 4096},
}
REGISTRY = {key: {"role": f"web-app-{key}"} for key in ("a", "b", "c")}


def _ran(extra_vars: tuple[str, ...]) -> list[str]:
    """Args:
        extra_vars: the extra vars that narrow the tests of one deploy.

    Returns:
        the tests that deploy runs.
    """
    values = dict(extra.split("=", 1) for extra in extra_vars)
    off = switched_off([arg for extra in extra_vars for arg in ("-e", extra)])
    ran = [kind for kind, switch in KINDS.items() if switch not in off]
    if "DEPLOY_RUNS_BROWSER_TESTS" in off:
        return ran
    only = values.get("test_e2e_playwright_only_roles", ",".join(SUITES)).split(",")
    skip = values.get("test_e2e_playwright_skip_roles", "").split(",")
    return [*ran, *(s for s in SUITES if s in only and s not in skip)]


class TestBrowserJobs(unittest.TestCase):
    def setUp(self) -> None:
        self.swarm = dict(SWARM)
        self.enterContext(
            mock.patch.object(
                parts,
                "_section",
                side_effect=lambda app, _name, _root: self.swarm if app == APP else {},
            )
        )
        self.enterContext(
            mock.patch.object(
                parts,
                "get_role_provides",
                side_effect=lambda _path, role_name: (
                    parts.SSO_SERVICE if role_name == SIGN_IN else None
                ),
            )
        )

        self.enterContext(
            mock.patch.object(
                parts, "build_service_registry_from_roles_dir", return_value=REGISTRY
            )
        )

    def _row(self, variant: int = 1) -> dict[str, list[tuple[str, str]]]:
        """Args:
            variant: the variant of the row.

        Returns:
            per job of the row its tests as pairs of deploy and test.
        """
        row = {}
        for part in parts.parts_of(APP, str(variant), "swarm"):
            narrowed = [deploy.first_tested_by(APP, variant, part, SUITES)]
            if not parts.ends_after_first(APP, str(variant), part):
                narrowed.append(deploy.tested_by(APP, variant, part, SUITES))
            row[part] = [
                (after, test)
                for after, extra_vars in zip(DEPLOYS, narrowed, strict=False)
                for test in _ran(extra_vars)
            ]
        return row

    def test_the_jobs_together_run_what_the_whole_row_runs(self) -> None:
        whole = {
            (after, test) for after in DEPLOYS for test in ("cli", "detached", *SUITES)
        }
        self.assertEqual(set(self._row(0)[""]), whole)
        split = [pair for tests in self._row().values() for pair in tests]
        self.assertEqual(set(split), whole)
        self.assertEqual(
            {test for after, test in split if split.count((after, test)) > 1},
            {SIGN_IN},
        )

    def test_a_row_without_a_third_job_loses_nothing_either(self) -> None:
        self.swarm["jobs"] = {1: 5}
        self.assertNotIn(parts.THIRD, self._row())
        split = {pair for tests in self._row().values() for pair in tests}
        self.assertEqual(split, set(self._row(0)[""]))

    def test_a_number_that_leaves_a_test_without_a_job_stops_the_plan(self) -> None:
        for jobs in (3, 4, 7):
            self.swarm["jobs"] = {1: jobs}
            with (
                self.subTest(jobs=jobs),
                self.assertRaisesRegex(ValueError, f"swarm.jobs is {jobs} with 3"),
            ):
                parts.parts_of(APP, "1", "swarm")

    def test_every_job_runs_its_own_share(self) -> None:
        row = self._row()
        self.assertEqual(tuple(row), parts.ALL_PARTS)
        self.assertEqual(row["fourth"], [("first", SIGN_IN), ("first", "web-app-a")])
        self.assertEqual(row["sixth"], [("second", SIGN_IN), ("second", "web-app-c")])
        self.assertEqual(row["second"], [("second", SIGN_IN), ("second", APP)])
        self.assertEqual(row["third"], [("second", "cli"), ("second", "detached")])

    def test_a_service_no_role_provides_stops_every_job_that_reads_it(self) -> None:
        self.swarm["browser_jobs"] = {1: [{"after": "second", "suites": ["a", "typo"]}]}
        self.swarm["jobs"] = {1: 4}
        for part in ("second", "fourth"):
            with (
                self.subTest(part=part),
                self.assertRaisesRegex(ValueError, "no role provides typo"),
            ):
                deploy.tested_by(APP, 1, part, SUITES)

    def test_only_a_deploy_without_tests_gets_the_lower_floor(self) -> None:
        floor = "COMPOSE_PRUNE_FREE_FLOOR_MIB=4096"
        self.assertEqual(
            [
                part
                for part in parts.parts_of(APP, "1", "swarm")
                if floor in deploy.first_tested_by(APP, 1, part, SUITES)
            ],
            ["second", "third", "fifth", "sixth"],
        )
        for part in parts.ALL_PARTS:
            with self.subTest(part=part):
                self.assertNotIn(floor, deploy.tested_by(APP, 1, part, SUITES))
        self.swarm["prune_floor_mib"] = {}
        self.assertNotIn(floor, deploy.first_tested_by(APP, 1, "third", SUITES))

    def test_every_label_reads_back_its_job(self) -> None:
        entries = axes.assign(
            [{"name": APP, "variant": 1, "modes": ("swarm",), "priority": False}],
            sweep=0,
            network_input="clearnet",
            distros=axes.DISTROS,
            filesystems=axes.FILESYSTEMS,
            baselines=lambda *_row: None,
            migration_mode="disabled",
        )
        self.assertEqual(
            tuple(axes.parse_label(f"ci / {e['label']}").part for e in entries),
            parts.ALL_PARTS,
        )
        self.assertEqual(len({entry["artifact"] for entry in entries}), len(entries))


if __name__ == "__main__":
    unittest.main()
