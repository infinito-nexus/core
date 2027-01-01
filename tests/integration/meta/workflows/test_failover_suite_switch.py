# covers: .github/workflows/call-orchestrator.yml .github/workflows/entry-manual-steer.yml
from __future__ import annotations

import json
import unittest
from typing import NamedTuple

from tests.utils.ci.workflow.expression import evaluate, truthy
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"


class Suite(NamedTuple):
    """Args:
    chosen_by: the input of the manual run that names an engine.
    variable: the repository variable that switches the suite on.
    job: the job of the orchestrator that calls the suite.
    workflow: the file of the suite.
    matrix_job: the job of that file with one row per engine.
    """

    chosen_by: str
    variable: str
    job: str
    workflow: str
    matrix_job: str


SWARM = Suite(
    "failover",
    "INFINITO_CI_SWARM_DATA",
    "test-swarm-data",
    "call-test-swarm-data.yml",
    "failover",
)
KUBERNETES = Suite(
    "kubernetes_data",
    "INFINITO_CI_KUBERNETES_DATA",
    "test-kubernetes-data",
    "call-test-kubernetes-data.yml",
    "data",
)
SUITES = (SWARM, KUBERNETES)


def _engines(
    suite: Suite,
    chosen: dict[str, str],
    variables: dict[str, str],
    images: str = "success",
) -> list[str]:
    """Args:
        suite: the suite that is asked about.
        chosen: the inputs a person sets in the manual run; the others keep
            their default.
        variables: the variables of the repository.
        images: the result of the job that builds the images.

    Returns:
        The engines whose data suite the orchestrator starts.
    """
    manual = load_yaml_any(str(WORKFLOWS / "entry-manual-steer.yml"))
    triggers = manual.get("on", manual.get(True))
    asked = {
        each.chosen_by: triggers["workflow_dispatch"]["inputs"][each.chosen_by][
            "default"
        ]
        for each in SUITES
    } | chosen
    handed = manual["jobs"]["ci-orchestrator"]["with"]
    context = {
        "inputs": {
            each.chosen_by: evaluate(handed[each.chosen_by], {"inputs": asked})
            for each in SUITES
        },
        "vars": variables,
        "needs": {
            "build-ci-images": {"result": images},
            "images-mirror-missing": {"result": "success"},
        },
    }
    job = load_yaml_any(str(WORKFLOWS / "call-orchestrator.yml"))["jobs"][suite.job]
    if not truthy(evaluate(job["if"], context, {"cancelled": lambda: False})):
        return []
    called = load_yaml_any(str(WORKFLOWS / suite.workflow))["jobs"]
    return evaluate(
        called[suite.matrix_job]["strategy"]["matrix"]["engine"],
        {"inputs": {"engine": evaluate(job["with"]["engine"], context)}},
        {"toJSON": json.dumps, "format": lambda text, value: text.format(value)},
    )


class TestDataSuiteSwitch(unittest.TestCase):
    def test_a_suite_runs_when_its_variable_or_the_manual_run_asks_for_it(
        self,
    ) -> None:
        for suite in SUITES:
            every = _engines(suite, {suite.chosen_by: "all"}, {})
            self.assertGreater(len(every), 1)
            for chosen, variable, expected in (
                ({}, "", []),
                ({}, "false", []),
                ({}, "true", every),
                ({suite.chosen_by: "redis"}, "", ["redis"]),
                ({suite.chosen_by: "redis"}, "true", ["redis"]),
            ):
                with self.subTest(suite=suite.job, chosen=chosen, variable=variable):
                    self.assertEqual(
                        expected, _engines(suite, chosen, {suite.variable: variable})
                    )

    def test_every_engine_of_a_suite_can_be_chosen_alone(self) -> None:
        manual = load_yaml_any(str(WORKFLOWS / "entry-manual-steer.yml"))
        inputs = manual.get("on", manual.get(True))["workflow_dispatch"]["inputs"]
        for suite in SUITES:
            with self.subTest(suite=suite.job):
                every = _engines(suite, {suite.chosen_by: "all"}, {})
                self.assertCountEqual(
                    ["auto", "all", *every], inputs[suite.chosen_by]["options"]
                )

    def test_a_manual_run_of_one_suite_leaves_the_other_alone(self) -> None:
        for asked, other in ((SWARM, KUBERNETES), (KUBERNETES, SWARM)):
            with self.subTest(asked=asked.job):
                self.assertEqual([], _engines(other, {asked.chosen_by: "all"}, {}))

    def test_no_suite_starts_without_the_images(self) -> None:
        for suite in SUITES:
            with self.subTest(suite=suite.job):
                self.assertEqual(
                    [],
                    _engines(
                        suite,
                        {suite.chosen_by: "all"},
                        {suite.variable: "true"},
                        images="failure",
                    ),
                )


if __name__ == "__main__":
    unittest.main()
