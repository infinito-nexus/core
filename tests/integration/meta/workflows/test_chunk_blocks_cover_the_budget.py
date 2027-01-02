from __future__ import annotations

import math
import re
import unittest
import unittest.mock

from cli.meta.ci import slots
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

WORKFLOW = PROJECT_ROOT / ".github/workflows/call-orchestrator.yml"
OF_THE_BLOCKS = (
    "index",
    "marker",
    "offset",
    "meshes",
    "chunk_gate",
    "vulnerability_db_built",
)
OF_THE_SELECTION = (
    "beside",
    "queue_rows",
    "resume_from_chunk",
    "fork_prereqs",
    "image_wait_attempts",
    "image_wait_sleep_seconds",
)


class TestChunkBlocksCoverTheBudget(unittest.TestCase):
    def test_the_declared_block_count_matches_the_orchestrator(self) -> None:
        jobs = load_yaml_any(str(WORKFLOW))["jobs"]
        declared = [
            name for name in jobs if re.fullmatch(r"test-deploy-chunk-\d+", name)
        ]
        self.assertEqual(
            len(declared),
            slots.chunk_blocks(),
            "INFINITO_CI_MAX_CHUNKS must equal the chunk jobs call-orchestrator.yml "
            "declares; a plan larger than the chain silently drops its tail",
        )

    def test_every_block_plans_from_the_same_inputs(self) -> None:
        jobs = load_yaml_any(str(WORKFLOW))["jobs"]
        plans = {
            name: {
                "secrets": job["secrets"],
                "inputs": {
                    key: value
                    for key, value in job["with"].items()
                    if key not in ("index", "marker")
                },
            }
            for name, job in jobs.items()
            if re.fullmatch(r"test-deploy-chunk-(\d+|beside)", name)
        }
        first = plans.pop("test-deploy-chunk-0")
        self.assertIn("test-deploy-chunk-beside", plans)
        for name, plan in plans.items():
            with self.subTest(name):
                self.assertEqual(
                    plan,
                    first,
                    "a block that plans from other inputs reads another row list, "
                    "so rows are skipped, doubled or deployed without their axis",
                )

    def test_the_selection_counts_the_rows_the_blocks_deploy(self) -> None:
        jobs = load_yaml_any(str(WORKFLOW))["jobs"]
        selection, block = jobs["validate-selection"], jobs["test-deploy-chunk-0"]
        self.assertEqual(
            {k: v for k, v in selection["with"].items() if k not in OF_THE_SELECTION},
            {
                "mode" if k == "modes" else k: v
                for k, v in block["with"].items()
                if k not in OF_THE_BLOCKS
            },
        )
        self.assertEqual(selection["secrets"], block["secrets"])

    def test_a_short_priority_chunk_strands_no_budget_under_a_run_cap(self) -> None:
        with unittest.mock.patch.dict("os.environ", {"INFINITO_CI_JOB_LIMIT": "256"}):
            filled = math.ceil(slots.available() / slots.chunk_size())
        self.assertGreaterEqual(
            slots.chunk_blocks(),
            filled + 1,
            "a priority chunk shorter than a block still occupies one, so the "
            "regular rows need a block beyond what the budget fills to spend "
            "the rest of it",
        )


if __name__ == "__main__":
    unittest.main()
