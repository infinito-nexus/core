# covers: .github/workflows/call-orchestrator.yml .github/workflows/entry-manual-steer.yml
from __future__ import annotations

import json
import unittest

from tests.utils.ci.workflow.expression import evaluate, truthy
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
VARIABLE = "INFINITO_CI_SWARM_DATA"


def _engines(chosen: str, variable: str, images: str = "success") -> list[str]:
    """Args:
        chosen: the failover input of the manual run.
        variable: the repository variable that switches the suite on.
        images: the result of the job that builds the images.

    Returns:
        The engines whose failover suite the orchestrator starts.
    """
    manual = load_yaml_any(str(WORKFLOWS / "entry-manual-steer.yml"))["jobs"]
    handed = evaluate(
        manual["ci-orchestrator"]["with"]["failover"], {"inputs": {"failover": chosen}}
    )
    job = load_yaml_any(str(WORKFLOWS / "call-orchestrator.yml"))["jobs"][
        "test-swarm-data"
    ]
    context = {
        "inputs": {"failover": handed},
        "vars": {VARIABLE: variable},
        "needs": {
            "build-ci-images": {"result": images},
            "images-mirror-missing": {"result": "success"},
        },
    }
    if not truthy(evaluate(job["if"], context, {"cancelled": lambda: False})):
        return []
    suite = load_yaml_any(str(WORKFLOWS / "call-test-swarm-data.yml"))["jobs"]
    listed = suite["failover"]["strategy"]["matrix"]["engine"]
    return evaluate(
        listed,
        {"inputs": {"engine": evaluate(job["with"]["engine"], context)}},
        {"toJSON": json.dumps, "format": lambda text, value: text.format(value)},
    )


class TestFailoverSuiteSwitch(unittest.TestCase):
    def test_the_suite_runs_when_the_variable_or_the_manual_run_asks_for_it(
        self,
    ) -> None:
        every = _engines("all", "")
        self.assertGreater(len(every), 1)
        for chosen, variable, expected in (
            ("auto", "", []),
            ("auto", "false", []),
            ("auto", "true", every),
            ("redis", "", ["redis"]),
            ("redis", "true", ["redis"]),
        ):
            with self.subTest(chosen=chosen, variable=variable):
                self.assertEqual(expected, _engines(chosen, variable))

    def test_no_suite_starts_without_the_images(self) -> None:
        self.assertEqual([], _engines("all", "true", images="failure"))


if __name__ == "__main__":
    unittest.main()
