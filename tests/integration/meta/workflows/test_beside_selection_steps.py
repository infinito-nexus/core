# covers: .github/workflows/call-test-deploy.yml .github/workflows/call-validation.yml
from __future__ import annotations

import unittest
from typing import Any

from tests.utils.ci.workflow.expression import evaluate, render, truthy
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any

WORKFLOW = PROJECT_ROOT / ".github/workflows/call-validation.yml"
DEPLOY = PROJECT_ROOT / ".github/workflows/call-test-deploy.yml"
CODE = "⬇️ Checkout the code under test"
NO_AXIS = (
    "pr_scope",
    "whitelist",
    "custom_roles",
    "db_topology",
    "sweep",
    "chunk_size",
    "beside",
    "resume_from_chunk",
    "fork_prereqs",
    "image_wait_attempts",
    "image_wait_sleep_seconds",
)
PLANNING = (
    "🔧 Set up Python",
    "📦 Install project (host venv)",
    "🎯 Resolve the roles the batches draw from",
    "🔀 Name the batches that start beside batch 0",
)


class TestBesideSelectionSteps(unittest.TestCase):
    def setUp(self) -> None:
        workflow = load_yaml_any(str(WORKFLOW))
        triggers = workflow.get("on") or workflow[True]
        self.call = triggers["workflow_call"]
        self.job = workflow["jobs"]["validation"]

    def _steps(self, **inputs: Any) -> dict[str, dict]:
        declared = self.call["inputs"].items()
        context = {
            "inputs": {name: body["default"] for name, body in declared} | inputs,
            "github": {"event_name": "push", "event": {}, "sha": "0" * 40},
        }
        return {
            step["name"]: {
                key: render(str(value), context)
                for key, value in (step.get("with") or {}).items()
            }
            for step in self.job["steps"]
            if truthy(evaluate(str(step.get("if", "true")), context))
        }

    def test_a_run_that_asks_plans_its_batches_without_any_selection(self) -> None:
        ran = self._steps(beside=True)
        self.assertEqual([name for name in ran if name in PLANNING], list(PLANNING))

    def test_a_run_that_does_not_ask_spends_no_step_on_it(self) -> None:
        self.assertEqual(set(self._steps()) & set(PLANNING), set())
        self.assertEqual(
            set(self._steps(priority="web-app-a")) & set(PLANNING), set(PLANNING[:2])
        )

    def test_the_planner_reads_the_history_and_the_tags_it_needs(self) -> None:
        for inputs, depth, tags in (
            ({"beside": True}, "0", "true"),
            ({"beside": True, "migration": "disabled"}, "0", "false"),
            ({}, "1", "false"),
        ):
            with self.subTest(inputs=inputs):
                checkout = self._steps(**inputs)[CODE]
                self.assertEqual(checkout["fetch-depth"], depth)
                self.assertEqual(checkout["fetch-tags"], tags)

    def test_the_planner_step_is_handed_every_axis_under_its_own_name(self) -> None:
        steps = {step["id"]: step for step in self.job["steps"] if "id" in step}
        context = {
            "inputs": {name: name for name in self.call["inputs"]},
            "steps": {"roles": {"outputs": {"whitelist": "the roles"}}},
        }
        handed = {
            step: {
                name: render(value, context)
                for name, value in steps[step]["env"].items()
            }
            for step in ("roles", "beside")
        }
        self.assertEqual(handed["roles"], {"INPUT_WHITELIST": "whitelist"})
        self.assertEqual(
            handed["beside"],
            {
                **{
                    f"INPUT_{name.upper()}": name
                    for name in self.call["inputs"]
                    if name not in NO_AXIS
                },
                "INPUT_RESUME": "resume_from_chunk",
                "INFINITO_WHITELIST": "the roles",
                "INFINITO_CI_SWEEP": "sweep",
                "INFINITO_CI_CHUNK_SIZE": "chunk_size",
            },
        )

    def test_the_planner_sees_the_database_axis_whenever_the_deploy_does(self) -> None:
        for asked, variable, expected in (
            ("true", "", "true"),
            ("", "true", "true"),
            ("", "", ""),
        ):
            context = {
                "inputs": {"db_topology": asked},
                "vars": {"INFINITO_CI_DB_TOPOLOGY": variable},
            }
            for path in (WORKFLOW, DEPLOY):
                with self.subTest(path.name, asked=asked, variable=variable):
                    switch = load_yaml_any(str(path))["env"]["INFINITO_CI_DB_TOPOLOGY"]
                    self.assertEqual(render(switch, context), expected)

    def test_the_caller_reads_what_the_planner_step_wrote(self) -> None:
        output = self.call["outputs"]["beside"]["value"]
        steps = {"beside": {"outputs": {"batches": "[]"}}}
        value = render(self.job["outputs"]["beside"], {"steps": steps})
        jobs = {"validation": {"outputs": {"beside": value}}}
        self.assertEqual(render(output, {"jobs": jobs}), "[]")


if __name__ == "__main__":
    unittest.main()
