# covers: meta/categories.yml meta/distros.yml roles/web-app-email/vars/main.yml roles/web-app-keycloak/vars/main.yml
from __future__ import annotations

import dataclasses
import tempfile
import unittest
from pathlib import Path

from tests.unit.python.utils.roles.lifecycle_evidence import _scenario
from tests.unit.python.utils.roles.lifecycle_evidence._tree import (
    Body,
    cli_test,
    role,
)
from utils.roles.lifecycle_evidence.criteria.inventory import load_groups
from utils.roles.lifecycle_evidence.model import FAILED, MET, MISSING
from utils.roles.lifecycle_evidence.proposal import Context, evaluate
from utils.roles.lifecycle_evidence.recorded import RecordedSources
from utils.roles.lifecycle_evidence.wave.plan import by_role
from utils.roles.meta_lookup import get_role_lifecycle

BACKEND = "svc-db-backend"


class TestProposal(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        base = Path(self._tmp.name)
        self.roles_dir = base / "roles"
        inventory = base / "inventory.yml"
        sources = RecordedSources(_scenario.build(self.roles_dir, inventory))
        self.ctx = Context(
            roles_dir=self.roles_dir,
            sources=sources,
            runs=sources.ci_runs(),
            n=_scenario.N,
            groups=load_groups(inventory),
            inventory=str(inventory),
            domain=_scenario.DOMAIN,
            agents=frozenset({"agent-bot"}),
            previous={},
        )

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _verdict_in(self, role: str, ctx: Context):
        current = get_role_lifecycle(self.roles_dir / role, role_name=role) or ""
        return evaluate(role, current, ctx)

    def _verdict(self, role: str):
        return self._verdict_in(role, self.ctx)

    def _status(self, role: str, stage: str, name: str) -> str:
        criteria = self._verdict(role).stages[stage]
        return next(c.status for c in criteria if c.name == name)

    def _after(self, failed: dict[str, list[tuple[str, str]]]) -> Context:
        previous = by_role(_scenario.previous_plan(failed))
        return dataclasses.replace(self.ctx, previous=previous)

    def test_each_role_gets_the_stage_its_evidence_supports(self) -> None:
        proposed = {role: self._verdict(role).proposed for role in _scenario.EXPECTED}
        self.assertEqual(proposed, _scenario.EXPECTED)

    def test_a_role_missing_exactly_one_criterion_stays(self) -> None:
        verdict = self._verdict("web-app-onemissing")
        unmet = [c.name for c in verdict.stages["rc"] if c.status != MET]
        self.assertEqual((verdict.proposed, unmet), (None, ["review"]))

    def test_only_the_newest_n_runs_that_deployed_the_role_count(self) -> None:
        self.assertEqual(self._status("web-app-alpha", "alpha", "deploy"), MET)

    def test_too_few_runs_leave_the_ci_criterion_missing_not_failed(self) -> None:
        self.assertEqual(self._status("web-app-thin", "alpha", "deploy"), MISSING)

    def test_a_red_counted_run_fails_the_ci_criterion(self) -> None:
        self.assertEqual(self._status("web-app-red", "alpha", "deploy"), FAILED)

    def test_an_integration_no_test_exercises_fails_beta(self) -> None:
        self.assertEqual(self._status(_scenario.DRIFT, "beta", "integrations"), FAILED)

    def test_a_demotion_needs_the_same_criterion_failed_in_two_waves(self) -> None:
        drift = _scenario.DRIFT
        waves = {
            "first wave": {},
            "other criterion before": {drift: [("beta", "readme")]},
            "same criterion before": {drift: [("beta", "integrations")]},
        }
        proposed = {
            label: self._verdict_in(drift, self._after(failed)).proposed
            for label, failed in waves.items()
        }
        self.assertEqual(
            proposed,
            {
                "first wave": None,
                "other criterion before": None,
                "same criterion before": _scenario.DEMOTED[drift],
            },
        )

    def test_a_role_outside_production_is_not_probed(self) -> None:
        criteria = self._verdict("web-app-alpha").stages
        self.assertNotIn("rc", criteria)
        traffic = next(
            c
            for c in self._verdict("web-app-red").stages["rc"]
            if c.name == "production-traffic"
        )
        self.assertEqual((traffic.status, traffic.links), (FAILED, ()))

    def test_a_role_off_the_ladder_gets_no_proposal(self) -> None:
        verdict = evaluate("web-app-alpha", "pre-alpha", self.ctx)
        self.assertEqual((verdict.proposed, verdict.stages), (None, {}))

    def test_a_backend_role_trades_the_browser_criteria_for_its_cli_test(
        self,
    ) -> None:
        role_dir = role(self.roles_dir, BACKEND, "rc", Body("", None, "# B\n"))
        cli_test(role_dir, "DB=x\n", "#!/usr/bin/env bash\ntrue\n")

        def names(name: str) -> set[str]:
            stages = evaluate(name, "rc", self.ctx).stages
            return {c.name for criteria in stages.values() for c in criteria}

        web, backend = names("web-app-candidate"), names(BACKEND)
        self.assertEqual(
            (web - backend, backend - web),
            ({"playwright", "sso", "production-traffic"}, {"cli"}),
        )


if __name__ == "__main__":
    unittest.main()
