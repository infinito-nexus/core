# covers: default.env
# nocheck: workflow-references  synthetic fixture workflows, not repository files
from __future__ import annotations

import textwrap
import unittest
import unittest.mock as mock
from pathlib import Path
from tempfile import TemporaryDirectory

from cli.meta.ci import slots
from utils.cache.files import PROJECT_ROOT
from utils.env.parser import parse_static_env

_SETTINGS = {
    "INFINITO_CI_JOB_LIMIT": "256",
    "INFINITO_CI_CONCURRENCY": "20",
    "INFINITO_CI_QUEUE_HOURS": "24",
    "INFINITO_CI_MAX_CHUNKS": "3",
}


def _write(root: Path, rel: str, content: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(textwrap.dedent(content), encoding="utf-8")


def _tree(timeout: int = 355) -> TemporaryDirectory:
    tmp = TemporaryDirectory()
    root = Path(tmp.name)
    _write(
        root,
        slots._ORCHESTRATOR,
        """
        jobs:
          gate: {}
          build:
            needs: [gate]
          test-deploy-chunk-0:
            needs: [build]
            uses: ./.github/workflows/call-test-deploy.yml
          test-deploy-chunk-1:
            needs: [test-deploy-chunk-0]
            uses: ./.github/workflows/call-test-deploy.yml
          test-deploy-chunk-beside:
            needs: [build]
            strategy:
              matrix:
                include: ${{ fromJSON(needs.build.outputs.beside) }}
            uses: ./.github/workflows/call-test-deploy.yml
          installs:
            needs: [gate]
            uses: ./.github/workflows/installs.yml
          done:
            needs: [test-deploy-chunk-0, test-deploy-chunk-1]
        """,
    )
    _write(
        root,
        slots._DEPLOY_WORKFLOW,
        f"""
        jobs:
          discover: {{}}
          deploy:
            timeout-minutes: {timeout}
            strategy:
              matrix:
                include: ${{{{ fromJson(needs.discover.outputs.apps) }}}}
        """,
    )
    _write(
        root,
        ".github/workflows/installs.yml",
        """
        jobs:
          static:
            strategy:
              matrix:
                distro: [a, b, c]
          dynamic:
            strategy:
              matrix:
                include: ${{ fromJson(needs.x.outputs.y) }}
        """,
    )
    _write(
        root,
        ".github/workflows/entry-small.yml",
        """
        jobs:
          orchestrate:
            uses: ./.github/workflows/call-orchestrator.yml
        """,
    )
    _write(
        root,
        ".github/workflows/entry-big.yml",
        """
        jobs:
          policy: {}
          release:
            uses: ./.github/workflows/installs.yml
          orchestrate:
            uses: ./.github/workflows/call-orchestrator.yml
        """,
    )
    return tmp


class TestReservedSlots(unittest.TestCase):
    def test_counts_the_whole_chain_but_not_chunk_matrices(self) -> None:
        with _tree() as tmp:
            self.assertEqual(
                slots.reserved_slots(Path(tmp)),
                2 + 1 + 1 + (3 + slots._DYNAMIC_MATRIX_ESTIMATE) + 1,
            )

    def test_a_chunk_block_reserves_only_its_discover_job(self) -> None:
        with _tree() as tmp:
            root = Path(tmp)
            jobs = slots._jobs(slots._load_workflow(root / slots._ORCHESTRATOR))
            self.assertEqual(
                slots._job_slots(
                    root, jobs["test-deploy-chunk-0"], count_dynamic=False
                ),
                1,
            )

    def test_a_block_outside_the_chunk_prefix_is_charged_its_matrix(self) -> None:
        with _tree() as tmp:
            root = Path(tmp)
            jobs = slots._jobs(slots._load_workflow(root / slots._ORCHESTRATOR))
            self.assertEqual(
                slots._job_slots(root, jobs["test-deploy-chunk-0"], count_dynamic=True),
                1 + slots._DYNAMIC_MATRIX_ESTIMATE,
            )

    def test_the_job_beside_chunk_0_replaces_blocks_that_are_counted_already(
        self,
    ) -> None:
        with _tree() as tmp:
            breakdown = dict(slots.reserved_breakdown(Path(tmp)))
        self.assertEqual(breakdown["test-deploy-chunk-1"], 1)
        self.assertEqual(breakdown["test-deploy-chunk-beside"], 0)


class TestParallelRows(unittest.TestCase):
    def test_the_other_jobs_of_the_run_keep_their_runners(self) -> None:
        for concurrency, rows in (("500", 478), ("20", -2)):
            with (
                self.subTest(concurrency=concurrency),
                _tree() as tmp,
                mock.patch.dict(
                    "os.environ",
                    {**_SETTINGS, "INFINITO_CI_CONCURRENCY": concurrency},
                ),
            ):
                self.assertEqual(slots.parallel_rows(Path(tmp)), rows)


class TestEntryOverhead(unittest.TestCase):
    def test_worst_entry_counts_jobs_around_its_orchestrator_call(self) -> None:
        with _tree() as tmp:
            self.assertEqual(
                slots.entry_overhead(Path(tmp)),
                1 + (3 + slots._DYNAMIC_MATRIX_ESTIMATE),
            )


class TestJobTimeout(unittest.TestCase):
    def test_read_from_the_deploy_workflow(self) -> None:
        with _tree(timeout=120) as tmp:
            self.assertEqual(slots.job_timeout_minutes(Path(tmp)), 120)

    def test_a_missing_timeout_fails_loudly(self) -> None:
        with _tree() as tmp:
            root = Path(tmp)
            _write(root, slots._DEPLOY_WORKFLOW, "jobs:\n  deploy: {}\n")
            with self.assertRaises(SystemExit):
                slots.job_timeout_minutes(root)


class TestChunkArithmetic(unittest.TestCase):
    def test_waves_fit_inside_the_queue_window(self) -> None:
        with _tree(timeout=355) as tmp, mock.patch.dict("os.environ", _SETTINGS):
            self.assertEqual(slots.waves(Path(tmp)), 4)
            self.assertEqual(slots.chunk_size(Path(tmp)), 80)

    def test_a_timeout_at_the_window_leaves_one_wave(self) -> None:
        with _tree(timeout=24 * 60) as tmp, mock.patch.dict("os.environ", _SETTINGS):
            self.assertEqual(slots.waves(Path(tmp)), 1)

    def test_a_timeout_beyond_the_window_still_leaves_one_wave(self) -> None:
        with _tree(timeout=30 * 60) as tmp, mock.patch.dict("os.environ", _SETTINGS):
            self.assertEqual(slots.waves(Path(tmp)), 1)

    def test_chunk_count_is_capped_by_the_declared_blocks(self) -> None:
        with (
            _tree() as tmp,
            mock.patch.dict("os.environ", {**_SETTINGS, "INFINITO_CI_MAX_CHUNKS": "2"}),
        ):
            self.assertEqual(slots.chunk_count(Path(tmp)), 2)

    def test_a_small_budget_needs_a_single_chunk(self) -> None:
        with (
            _tree() as tmp,
            mock.patch.dict("os.environ", {**_SETTINGS, "INFINITO_CI_JOB_LIMIT": "30"}),
        ):
            root = Path(tmp)
            self.assertEqual(slots.chunk_count(root), 1)
            self.assertEqual(slots.rows_per_sweep(root), slots.available(root))

    def test_a_job_cap_below_the_reservations_fails_loudly(self) -> None:
        with (
            _tree() as tmp,
            mock.patch.dict("os.environ", {**_SETTINGS, "INFINITO_CI_JOB_LIMIT": "1"}),
            self.assertRaises(SystemExit),
        ):
            slots.available(Path(tmp))

    def test_deploy_rows_reports_a_cap_below_the_reservations_without_aborting(
        self,
    ) -> None:
        with (
            _tree() as tmp,
            mock.patch.dict("os.environ", {**_SETTINGS, "INFINITO_CI_JOB_LIMIT": "1"}),
        ):
            self.assertLessEqual(slots.deploy_rows(Path(tmp)), 0)

    def test_rows_per_sweep_never_exceeds_the_run_job_cap(self) -> None:
        with _tree() as tmp, mock.patch.dict("os.environ", _SETTINGS):
            root = Path(tmp)
            self.assertLessEqual(slots.rows_per_sweep(root), slots.available(root))

    def test_enterprise_concurrency_leaves_the_job_cap_as_the_only_limit(
        self,
    ) -> None:
        with (
            _tree() as tmp,
            mock.patch.dict(
                "os.environ",
                {
                    **_SETTINGS,
                    "INFINITO_CI_CONCURRENCY": "500",
                    "INFINITO_CI_CHUNK_SIZE": "0",
                },
            ),
        ):
            root = Path(tmp)
            self.assertGreater(slots.chunk_size(root), slots.available(root))
            self.assertEqual(slots.chunk_count(root), 1)
            self.assertEqual(slots.rows_per_sweep(root), slots.available(root))

    def test_no_chunk_outgrows_one_job_matrix(self) -> None:
        for override in ("0", str(slots.MATRIX_JOB_CAP * 4)):
            with (
                self.subTest(override=override),
                _tree() as tmp,
                mock.patch.dict(
                    "os.environ",
                    {
                        **_SETTINGS,
                        "INFINITO_CI_CONCURRENCY": "500",
                        "INFINITO_CI_CHUNK_SIZE": override,
                    },
                ),
            ):
                self.assertEqual(slots.chunk_size(Path(tmp)), slots.MATRIX_JOB_CAP)

    def test_a_chunk_size_override_never_reads_the_deploy_timeout(self) -> None:
        with (
            mock.patch.dict(
                "os.environ", {**_SETTINGS, "INFINITO_CI_CHUNK_SIZE": "40"}
            ),
            mock.patch.object(slots, "waves", side_effect=SystemExit("no timeout")),
        ):
            self.assertEqual(slots.chunk_size(), 40)

    def test_no_run_job_cap_fills_every_declared_block(self) -> None:
        with (
            _tree() as tmp,
            mock.patch.dict(
                "os.environ",
                {
                    **_SETTINGS,
                    "INFINITO_CI_JOB_LIMIT": "0",
                    "INFINITO_CI_CONCURRENCY": "500",
                    "INFINITO_CI_CHUNK_SIZE": "0",
                },
            ),
        ):
            root = Path(tmp)
            self.assertEqual(slots.chunk_count(root), 3)
            self.assertEqual(slots.rows_per_sweep(root), 3 * slots.MATRIX_JOB_CAP)


class TestConcurrencySetting(unittest.TestCase):
    def test_an_empty_or_blank_value_falls_back_to_default_env(self) -> None:
        declared = int(
            parse_static_env(PROJECT_ROOT / "default.env")["INFINITO_CI_CONCURRENCY"]
        )
        for raw in ("", "   "):
            with (
                self.subTest(raw=raw),
                mock.patch.dict("os.environ", {"INFINITO_CI_CONCURRENCY": raw}),
            ):
                self.assertEqual(slots.setting("INFINITO_CI_CONCURRENCY"), declared)

    def test_a_set_value_wins_over_default_env(self) -> None:
        with mock.patch.dict("os.environ", {"INFINITO_CI_CONCURRENCY": "500"}):
            self.assertEqual(slots.setting("INFINITO_CI_CONCURRENCY"), 500)


class TestRenderMatrix(unittest.TestCase):
    def test_table_lists_every_job_and_the_chunk_arithmetic(self) -> None:
        with (
            _tree() as tmp,
            mock.patch.object(slots, "PROJECT_ROOT", Path(tmp)),
            mock.patch.dict("os.environ", _SETTINGS),
        ):
            table = slots.render_matrix()
        self.assertIn("installs", table)
        self.assertRegex(table, r"job limit \(INFINITO_CI_JOB_LIMIT\)\s+256\n")
        for row in ("chunk size", "chunks filled", "rows per sweep", "waves"):
            self.assertIn(row, table)


if __name__ == "__main__":
    unittest.main()
