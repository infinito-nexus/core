from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml

WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "call-test-deploy.yml"
LIVE_LOG = "${RUNNER_TEMP}/host-metrics-live.log"


class WorkflowWiringTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        workflow = load_yaml(str(WORKFLOW))
        cls.steps = workflow["jobs"]["deploy"]["steps"]
        cls.runs = [str(step.get("run", "")) for step in cls.steps]
        cls.sampler = next(
            i for i, run in enumerate(cls.runs) if "host-metrics-sampler.sh" in run
        )

    def _index(self, needle: str) -> int:
        return next(i for i, run in enumerate(self.runs) if needle in run)

    def test_the_sampler_detaches_into_the_rescue_base_on_real_runners(self) -> None:
        self.assertEqual(
            self.runs[self.sampler],
            "nohup ./scripts/tests/deploy/ci/host-metrics-sampler.sh "
            '"${INFINITO_RESCUE_DIAGNOSTICS_BASE}/host-metrics.log" '
            f'>"{LIVE_LOG}" 2>&1 &',
        )
        self.assertEqual(self.steps[self.sampler].get("if"), "${{ !env.ACT }}")

    def test_the_sampler_starts_after_the_rescue_base_and_before_any_deploy(
        self,
    ) -> None:
        self.assertLess(self._index("^INFINITO_RESCUE_DIAGNOSTICS_BASE="), self.sampler)
        self.assertLess(self.sampler, self._index("00_one.sh"))
        self.assertLess(self.sampler, self._index("ci/all.sh"))

    def test_the_rescue_upload_ships_the_base_even_after_a_red_deploy(self) -> None:
        upload = next(
            step
            for step in self.steps
            if str(step.get("with", {}).get("name", "")).startswith(
                "rescue-diagnostics-"
            )
        )
        self.assertEqual(
            upload["with"]["path"], "${{ env.INFINITO_RESCUE_DIAGNOSTICS_BASE }}/"
        )
        self.assertIn("always()", upload["if"])


if __name__ == "__main__":
    unittest.main()
