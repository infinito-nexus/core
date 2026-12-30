# covers: meta/categories.yml meta/distros.yml
from __future__ import annotations

import itertools
import unittest

from cli.meta.ci.failure_rows import (
    Deploy,
    Failure,
    Report,
    artifact_name,
    deploys,
    issue_body,
    issue_row,
    judge,
    read_report,
    read_row,
    settled_body,
    tied_axes,
)
from utils.github.variant.migration import migration_glyph
from utils.github.variant.parts import ALL_PARTS, PARTS, WHOLE
from utils.github.variant.pools import ARCHITECTURES, DISTROS, FILESYSTEMS, MODES
from utils.github.variant.topology import TOPOLOGIES
from utils.networks.reachability import NODE_MODES

ROLE = "web-app-nextcloud"
RUN_URL = "https://github.com/o/r/actions/runs/{run}"
ONION = Failure("compose", "1", "tor", "debian", "zfs", "amd64")
EVERY_ROW = [
    Failure(*axes)
    for axes in itertools.product(
        MODES,
        ("", "3", "0-1-2"),
        NODE_MODES,
        ("", *DISTROS),
        ("", *FILESYSTEMS),
        ("", *ARCHITECTURES),
        (False, True),
        ("", *TOPOLOGIES),
        (False, True),
        (*WHOLE, *ALL_PARTS),
    )
]


def _deploy(run: int, conclusion: str | None, row: Failure) -> Deploy:
    return Deploy(run, ROLE, row, conclusion, f"{RUN_URL.format(run=run)}/job/{run}")


def _failures(*rows: Failure) -> set[tuple[int, Failure]]:
    return set(enumerate(rows))


def _proof(rows: list[Failure], seen: list[Deploy]) -> str | None:
    """
    Args:
        rows: what the report records for run 10.
        seen: deploy jobs, newest run first.

    Returns:
        The page of the job that proves the first row.
    """
    proofs, _ = judge(ROLE, [(10, row) for row in rows], 2, seen)
    green = dict(proofs).get(rows[0])
    return green and green.url


class TestReadBack(unittest.TestCase):
    def test_every_row_comes_back_as_it_was_written(self) -> None:
        self.assertEqual(
            [read_row(ROLE, issue_row(ROLE, row)) for row in EVERY_ROW], EVERY_ROW
        )

    def test_a_report_comes_back_as_it_was_written(self) -> None:
        url = RUN_URL.format(run=7)
        body = issue_body(ROLE, EVERY_ROW, run_url=url, excerpt="`meta.txt`")
        self.assertEqual(read_report(body), Report(ROLE, url, EVERY_ROW))

    def test_a_row_inside_the_excerpt_is_not_read(self) -> None:
        fake = issue_body(ROLE, [ONION], run_url=RUN_URL.format(run=9), excerpt="")
        clearnet = ONION._replace(network="clearnet")
        url = RUN_URL.format(run=7)
        body = issue_body(ROLE, [clearnet], run_url=url, excerpt=fake)
        self.assertEqual(read_report(body), Report(ROLE, url, [clearnet]))

    def test_the_comment_an_issue_closes_with_is_no_report(self) -> None:
        green = _deploy(11, "success", ONION)
        self.assertIsNone(read_report(settled_body(ROLE, [(ONION, green)])))

    def test_the_comment_names_where_the_deploy_passed(self) -> None:
        elsewhere = ONION._replace(distro="fedora", filesystem="btrfs")
        green = _deploy(11, "success", elsewhere)
        line = settled_body(ROLE, [(ONION, green)]).splitlines()[-1]
        self.assertTrue(line.startswith(issue_row(ROLE, ONION)))
        self.assertTrue(line.endswith(f"on `fedora`/`btrfs` in {green.url}"))

    def test_an_edited_report_does_not_read_back(self) -> None:
        body = issue_body(
            ROLE, [ONION], run_url=RUN_URL.format(run=7), excerpt="excerpt"
        )
        edits = {
            "another artifact": body.replace("zfs-amd64", "zfs-arm64"),
            "another role": body.replace(f"**{ROLE}**", "**web-app-xwiki**"),
            "a row without its artifact": body.replace(" — artifact", " artifact"),
            "a line that is no row": body.replace("deploys:\n", "deploys:\nnote\n"),
            "no rows": body.replace(issue_row(ROLE, ONION), ""),
            "other line ends": body.replace("\n", "\r\n"),
            "a note above it": f"> being looked at\n\n{body}",
            "an empty line above it": f"\n{body}",
        }
        for name, edited in edits.items():
            with self.subTest(name), self.assertRaises(ValueError):
                read_report(edited)


class TestDeploys(unittest.TestCase):
    def test_a_job_keeps_its_run_conclusion_and_page(self) -> None:
        jobs = [
            {"name": "🧹 Lint", "conclusion": "success", "html_url": "https://x/1"},
            {
                "name": f"x / 0️⃣ Batch / 🐳🧅🛣️🌀🦓🖥️🐙{ROLE}#1",
                "conclusion": "success",
                "html_url": "https://x/2",
            },
        ]
        self.assertEqual(
            deploys(7, jobs), [Deploy(7, ROLE, ONION, "success", "https://x/2")]
        )

    def test_an_upgrade_job_is_told_from_a_fresh_one(self) -> None:
        rows = [
            deploys(
                7,
                [
                    {
                        "name": f"🐳🧅🛣️🌀🦓🖥️🐙{migration_glyph(migrated)}{ROLE}#1",
                        "conclusion": "failure",
                        "html_url": "https://x/1",
                    }
                ],
            )[0].row
            for migrated in (True, False)
        ]
        self.assertEqual(rows, [ONION._replace(migration=True), ONION])
        self.assertNotEqual(*(artifact_name(ROLE, row) for row in rows))


class TestTiedAxes(unittest.TestCase):
    def test_one_failure_ties_nothing(self) -> None:
        self.assertEqual(tied_axes(ONION, _failures(ONION)), [])

    def test_two_failures_on_one_distro_tie_the_distro(self) -> None:
        again = ONION._replace(filesystem="ext4")
        self.assertEqual(tied_axes(ONION, _failures(ONION, again)), ["distro"])

    def test_two_failures_on_one_filesystem_tie_the_filesystem(self) -> None:
        again = ONION._replace(distro="fedora")
        self.assertEqual(tied_axes(ONION, _failures(ONION, again)), ["filesystem"])

    def test_the_same_failure_in_two_runs_ties_both(self) -> None:
        self.assertEqual(
            tied_axes(ONION, _failures(ONION, ONION)), ["distro", "filesystem"]
        )

    def test_a_third_failure_elsewhere_unties(self) -> None:
        again = ONION._replace(filesystem="ext4")
        elsewhere = ONION._replace(distro="fedora", filesystem="btrfs")
        self.assertEqual(tied_axes(ONION, _failures(ONION, again, elsewhere)), [])

    def test_a_failure_of_another_combination_does_not_count(self) -> None:
        other = ONION._replace(network="clearnet")
        self.assertEqual(tied_axes(ONION, _failures(ONION, other)), [])


class TestProof(unittest.TestCase):
    def test_the_newest_later_pass_is_the_proof(self) -> None:
        seen = [_deploy(run, "success", ONION) for run in (13, 12, 11)]
        self.assertEqual(_proof([ONION], seen), seen[0].url)

    def test_a_pass_of_another_combination_is_no_proof(self) -> None:
        others = {
            "network": ("clearnet", "multi"),
            "vpn": (True,),
            "mode": ("swarm",),
            "variant": ("0", "0-1", ""),
            "architecture": ("arm64",),
            "db_topology": TOPOLOGIES,
            "migration": (True,),
        }
        for axis, values in others.items():
            for value in values:
                with self.subTest(axis, value=value):
                    seen = [_deploy(11, "success", ONION._replace(**{axis: value}))]
                    self.assertIsNone(_proof([ONION], seen))

    def test_a_pass_of_the_other_job_of_a_row_is_no_proof(self) -> None:
        first, second = (ONION._replace(mode="swarm", part=part) for part in PARTS)
        self.assertIsNone(_proof([first], [_deploy(12, "success", second)]))
        self.assertIsNotNone(_proof([first], [_deploy(12, "success", first)]))

    def test_only_a_success_is_proof(self) -> None:
        for conclusion in (
            "cancelled",
            "skipped",
            "neutral",
            "action_required",
            "stale",
            "startup_failure",
            None,
        ):
            with self.subTest(conclusion):
                seen = [_deploy(11, conclusion, ONION)]
                self.assertIsNone(_proof([ONION], seen))

    def test_a_pass_of_the_failed_run_or_an_older_one_is_no_proof(self) -> None:
        seen = [_deploy(run, "success", ONION) for run in (10, 9)]
        self.assertIsNone(_proof([ONION], seen))

    def test_a_pass_before_a_newer_failure_is_no_proof(self) -> None:
        for conclusion in ("failure", "timed_out"):
            with self.subTest(conclusion):
                red = _deploy(12, conclusion, ONION._replace(distro="fedora"))
                seen = [red, _deploy(11, "success", ONION)]
                self.assertIsNone(_proof([ONION], seen))

    def test_a_pass_beside_a_failure_of_the_same_run_is_no_proof(self) -> None:
        red = _deploy(11, "failure", ONION._replace(distro="fedora"))
        seen = [_deploy(11, "success", ONION), red]
        self.assertIsNone(_proof([ONION], seen))

    def test_a_failure_seen_once_passes_on_any_distro_and_filesystem(self) -> None:
        elsewhere = ONION._replace(distro="fedora", filesystem="ext4")
        seen = [_deploy(11, "success", elsewhere)]
        self.assertEqual(_proof([ONION], seen), seen[0].url)

    def test_a_failure_tied_to_a_distro_passes_only_there(self) -> None:
        rows = [ONION, ONION._replace(filesystem="ext4")]
        here = _deploy(11, "success", ONION._replace(filesystem="btrfs"))
        elsewhere = _deploy(12, "success", ONION._replace(distro="fedora"))
        self.assertIsNone(_proof(rows, [elsewhere]))
        self.assertEqual(_proof(rows, [elsewhere, here]), here.url)

    def test_a_failure_of_an_earlier_run_ties_the_row_too(self) -> None:
        elsewhere = _deploy(11, "success", ONION._replace(distro="fedora"))
        before = _deploy(8, "failure", ONION._replace(filesystem="ext4"))
        self.assertIsNone(_proof([ONION], [elsewhere, before]))
        self.assertEqual(_proof([ONION], [elsewhere]), elsewhere.url)

    def test_a_failure_tied_to_a_filesystem_passes_only_there(self) -> None:
        rows = [ONION, ONION._replace(distro="fedora")]
        here = _deploy(11, "success", ONION._replace(distro="arch"))
        elsewhere = _deploy(12, "success", ONION._replace(filesystem="ext4"))
        self.assertIsNone(_proof(rows, [elsewhere]))
        self.assertEqual(_proof(rows, [elsewhere, here]), here.url)


class TestJudge(unittest.TestCase):
    def test_a_variant_past_the_last_one_is_gone_even_with_a_pass(self) -> None:
        split = ONION._replace(variant="0-1")
        seen = [_deploy(11, "success", row) for row in (ONION, split)]
        for row in (ONION, split):
            with self.subTest(variant=row.variant):
                self.assertEqual(
                    judge(ROLE, [(10, row)], 1, seen),
                    ([], [f"{issue_row(ROLE, row)}, run 10: variant is gone"]),
                )
                self.assertEqual(len(judge(ROLE, [(10, row)], 2, seen)[0]), 1)


if __name__ == "__main__":
    unittest.main()
