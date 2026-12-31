# covers: roles/**
from __future__ import annotations

import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path

from cli.meta.ci import matrix, slots
from utils.cache.yaml import dump_yaml
from utils.github.variant import axes, baseline, parts
from utils.roles.mapping import ROLE_FILE_META_TESTS

HEAVY = "web-app-heavy"
LIGHT = "web-app-light"
SAME = ("row", "part", "artifact", "label")
THREE_PARTS = (*parts.PARTS, parts.THIRD)


def _row(name: str, variant: int, *modes: str, priority: bool = False) -> dict:
    return {"name": name, "variant": variant, "modes": modes, "priority": priority}


def _baseline(app: str, _mode: str, _architecture: str, _variant: str):
    return baseline.Baseline(app, "v9.1.0", ())


def _declared(jobs: int):
    tests = {"jobs": {1: jobs}}
    return mock.patch.object(
        parts,
        "_section",
        side_effect=lambda app, _name, _root: tests if app == HEAVY else {},
    )


def _entries(
    *rows: dict, migration_mode: str = "enabled", jobs: int = 2
) -> list[dict[str, str]]:
    with _declared(jobs):
        return axes.assign(
            rows,
            sweep=0,
            network_input="clearnet",
            distros=axes.DISTROS,
            filesystems=axes.FILESYSTEMS,
            baselines=_baseline,
            migration_mode=migration_mode,
        )


def _planned(
    entries: list[dict[str, str]],
    budget: int,
    size: int,
    offset: int = 0,
    jobs: int = 2,
):
    with (
        _declared(jobs),
        mock.patch.object(slots, "chunk_size", return_value=size),
        mock.patch.object(slots, "chunk_blocks", return_value=20),
    ):
        plan = matrix.chunks_of(entries, offset, budget)
    return [entry for chunk in plan for entry in chunk]


class TestTheTwoJobsOfARow(unittest.TestCase):
    def test_a_declared_swarm_row_becomes_two_jobs_on_the_same_axes(self) -> None:
        for migration_mode in ("enabled", "disabled"):
            with self.subTest(migration_mode=migration_mode):
                first, second = _entries(
                    _row(HEAVY, 1, "swarm"), migration_mode=migration_mode
                )
                self.assertEqual((first["part"], second["part"]), parts.PARTS)
                self.assertEqual(first["row"], second["row"])
                self.assertNotEqual(first["artifact"], second["artifact"])
                self.assertEqual(
                    {key: value for key, value in first.items() if key not in SAME},
                    {key: value for key, value in second.items() if key not in SAME},
                )

    def test_a_row_with_a_third_job_becomes_three_on_the_same_axes(self) -> None:
        jobs = _entries(_row(HEAVY, 1, "swarm"), jobs=3)
        self.assertEqual(tuple(job["part"] for job in jobs), THREE_PARTS)
        self.assertEqual(len({job["row"] for job in jobs}), 1)
        self.assertEqual(len({job["artifact"] for job in jobs}), 3)
        self.assertEqual(len({job["baseline"] for job in jobs}), 1)
        self.assertEqual(
            tuple(axes.parse_label(f"ci / {job['label']}").part for job in jobs),
            THREE_PARTS,
        )

    def test_a_number_no_split_has_stops_the_plan(self) -> None:
        for jobs in (0, 1, 4):
            with (
                self.subTest(jobs=jobs),
                self.assertRaisesRegex(ValueError, f"swarm.jobs is {jobs} with 0"),
            ):
                _entries(_row(HEAVY, 1, "swarm"), jobs=jobs)

    def test_every_other_row_stays_whole(self) -> None:
        for row in (
            _row(HEAVY, 0, "swarm"),
            _row(HEAVY, 1, "compose"),
            _row(LIGHT, 1, "swarm"),
        ):
            with self.subTest(row=row):
                (entry,) = _entries(row)
                self.assertEqual(entry["part"], "")
                self.assertEqual(entry["artifact"], entry["row"])

    def test_both_names_carry_the_part_and_read_back(self) -> None:
        for entry in _entries(_row(HEAVY, 1, "swarm"), _row(HEAVY, 0, "swarm")):
            with self.subTest(part=entry["part"]):
                label = axes.parse_label(f"ci / {entry['label']}")
                self.assertEqual(label.part, entry["part"])
                self.assertEqual(label.variant, entry["variant"])
                self.assertEqual(
                    axes.artifact_slug(
                        label.mode,
                        entry["apps"],
                        label.variant,
                        label.network,
                        label.distro,
                        label.filesystem,
                        label.architecture,
                        label.vpn,
                        label.migration,
                        label.part,
                    ),
                    entry["artifact"],
                )


class TestNoPartRunsAlone(unittest.TestCase):
    ROWS = (
        _row(LIGHT, 0, "swarm"),
        _row(HEAVY, 1, "swarm"),
        _row(LIGHT, 1, "swarm"),
    )

    def _parts_of_the_heavy_row(
        self, *rows: dict, jobs: int = 2, **cut: int
    ) -> list[str]:
        return sorted(
            entry["part"]
            for entry in _planned(_entries(*rows, jobs=jobs), jobs=jobs, **cut)
            if entry["apps"] == HEAVY
        )

    def test_every_cut_keeps_all_three_parts_or_the_row_goes(self) -> None:
        seen = {
            tuple(
                self._parts_of_the_heavy_row(
                    *self.ROWS, jobs=3, budget=budget, size=size, offset=offset
                )
            )
            for budget in range(1, 7)
            for size in (1, 2, 4)
            for offset in range(5)
        }
        self.assertEqual(seen, {(), THREE_PARTS})

    def test_every_cut_keeps_both_parts_or_the_row_goes(self) -> None:
        seen = set()
        for priority in (False, True):
            rows = [{**row, "priority": priority} for row in self.ROWS]
            for budget in range(1, 6):
                for size in (1, 2, 4):
                    for offset in range(4):
                        with self.subTest(
                            priority=priority, budget=budget, size=size, offset=offset
                        ):
                            found = tuple(
                                self._parts_of_the_heavy_row(
                                    *rows, budget=budget, size=size, offset=offset
                                )
                            )
                            self.assertIn(found, ((), parts.PARTS))
                            seen.add(found)
        self.assertEqual(seen, {(), parts.PARTS})

    def test_negative_control_the_bare_cut_leaves_one_part_alone(self) -> None:
        with mock.patch.object(parts, "without_lone_parts", lambda chunks: chunks):
            self.assertEqual(
                self._parts_of_the_heavy_row(*self.ROWS, budget=2, size=4), ["first"]
            )

    def test_the_other_rows_of_a_cut_stay(self) -> None:
        self.assertEqual(
            [
                entry["apps"]
                for entry in _planned(_entries(*self.ROWS), budget=2, size=4)
            ],
            [LIGHT],
        )

    def test_the_deploy_job_gets_the_part_and_not_the_row(self) -> None:
        first, _ = _entries(_row(HEAVY, 1, "swarm"))
        handed = {key for key in first if key not in matrix.DROPPED}
        self.assertIn("part", handed)
        self.assertNotIn("row", handed)


class TestDeclarations(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for app, tests in {
            HEAVY: {"swarm": {"jobs": {1: 2}, "spans_deploys": True}},
            LIGHT: {"cli": {"timeout": 900}},
        }.items():
            path = self.root / "roles" / app / ROLE_FILE_META_TESTS
            path.parent.mkdir(parents=True)
            dump_yaml(path, tests)

    def test_a_role_without_the_key_or_the_file_splits_nothing(self) -> None:
        self.assertEqual(
            [
                parts.declared_jobs(app, self.root)
                for app in (HEAVY, LIGHT, "web-app-none")
            ],
            [{1: 2}, {}, {}],
        )

    def test_only_a_declared_suite_spans_both_deploys(self) -> None:
        self.assertEqual(
            parts.spanning_roles([LIGHT, "web-app-none", HEAVY], self.root), [HEAVY]
        )


if __name__ == "__main__":
    unittest.main()
