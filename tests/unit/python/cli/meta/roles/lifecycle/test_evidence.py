# covers: .github/workflows/call-test-deploy.yml meta/categories.yml roles/**
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

from cli.meta.roles.lifecycle.evidence.__main__ import main
from cli.meta.roles.lifecycle.evidence.live import probe_refusal, run_outcomes
from tests.unit.python.utils.roles.lifecycle_evidence import _scenario
from tests.utils.ci.job_names import deploy_job_name
from utils.cache.files import read_text


def _job(mode: str, app: str, conclusion: str) -> dict:
    return {
        "name": deploy_job_name(mode, app),
        "status": "completed",
        "conclusion": conclusion,
        "url": f"https://job/{mode}/{app}",
    }


class TestEvidenceCli(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.roles_dir = self.base / "roles"
        self.inventory = self.base / "inventory.yml"
        self.recorded = self.base / "recorded.json"
        self.recorded.write_text(
            json.dumps(_scenario.build(self.roles_dir, self.inventory)),
            encoding="utf-8",
        )
        self.plan = self.base / "plan.json"
        self.previous = self.base / "previous.json"
        self.previous.write_text(json.dumps(_scenario.previous_plan({})))

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _argv(self, *, runs: bool, inventory: Path | None) -> list[str]:
        argv = ["--roles-dir", str(self.roles_dir)]
        argv += ["--runs", str(_scenario.N)] if runs else []
        argv += ["--inventory", str(inventory)] if inventory is not None else []
        return [
            *argv,
            "--production-domain",
            _scenario.DOMAIN,
            "--agent-accounts",
            "--recorded",
            str(self.recorded),
            "--previous-plan",
            str(self.previous),
            "--plan-out",
            str(self.plan),
        ]

    def _without(self, flag: str) -> list[str]:
        argv = self._argv(runs=True, inventory=self.inventory)
        del argv[argv.index(flag) : argv.index(flag) + 2]
        return argv

    def _abort(self, argv: list[str]) -> str:
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as caught:
            main(argv)
        self.assertNotEqual(caught.exception.code, 0)
        return err.getvalue()

    def test_the_plan_proposes_each_role_its_evidenced_stage(self) -> None:
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(self._argv(runs=True, inventory=self.inventory)), 0)
        verdicts = json.loads(read_text(str(self.plan)))["verdicts"]
        proposed = {
            v["role"]: v["proposed"]
            for v in verdicts
            if v["role"] in _scenario.EXPECTED
        }
        self.assertEqual(proposed, _scenario.EXPECTED)

    def test_a_missing_inventory_argument_aborts_naming_it(self) -> None:
        self.assertIn("--inventory", self._abort(self._argv(runs=True, inventory=None)))

    def test_an_inventory_path_that_does_not_exist_aborts_naming_it(self) -> None:
        absent = self.base / "absent.yml"
        stderr = self._abort(self._argv(runs=True, inventory=absent))
        self.assertIn("--inventory", stderr)

    def test_a_missing_n_aborts_naming_it(self) -> None:
        stderr = self._abort(self._argv(runs=False, inventory=self.inventory))
        self.assertIn("--runs", stderr)

    def test_a_missing_previous_plan_aborts_naming_it(self) -> None:
        self.assertIn("--previous-plan", self._abort(self._without("--previous-plan")))

    def test_a_previous_plan_without_verdicts_aborts_naming_it(self) -> None:
        self.previous.write_text("{}")
        argv = self._argv(runs=True, inventory=self.inventory)
        self.assertIn("--previous-plan", self._abort(argv))

    def test_a_previous_wave_failing_the_same_criterion_demotes(self) -> None:
        drift = _scenario.DRIFT
        failed = {drift: [("beta", "integrations")]}
        self.previous.write_text(json.dumps(_scenario.previous_plan(failed)))
        with contextlib.redirect_stdout(io.StringIO()):
            main(self._argv(runs=True, inventory=self.inventory))
        verdicts = json.loads(read_text(str(self.plan)))["verdicts"]
        proposed = next(v["proposed"] for v in verdicts if v["role"] == drift)
        self.assertEqual(proposed, _scenario.DEMOTED[drift])

    def test_live_mode_without_its_settings_aborts_naming_the_first(self) -> None:
        argv = self._argv(runs=True, inventory=self.inventory)
        argv[argv.index("--recorded") : argv.index("--recorded") + 2] = ["--live"]
        self.assertIn("--repo", self._abort(argv))


class TestRunOutcomes(unittest.TestCase):
    def test_a_red_compose_shard_wins_over_a_green_host_job_and_swarm_is_ignored(
        self,
    ) -> None:
        jobs = [
            _job("docker", "web-app-nextcloud", "failure"),
            _job("host", "web-app-nextcloud", "success"),
            _job("swarm", "web-app-gitea", "failure"),
            _job("docker", "web-app-gitea", "success"),
        ]
        outcomes = run_outcomes(jobs)
        self.assertEqual(
            {role: o.state for role, o in outcomes.items()},
            {"web-app-nextcloud": "failure", "web-app-gitea": "success"},
        )


class TestProbeRefusal(unittest.TestCase):
    def test_only_a_bare_https_url_on_the_production_domain_is_opened(self) -> None:
        domain = _scenario.DOMAIN
        opened = [f"https://web-app-x.{domain}/", f"https://{domain}/"]
        refused = [
            f"http://web-app-x.{domain}/",
            f"https://web-app-x.{domain}/../admin",
            f"https://user@web-app-x.{domain}/",
            f"https://web-app-x.{domain}:8443/",
            f"https://web-app-x.{domain}.evil.test/",
            f"https://evil{domain}/",
        ]
        self.assertEqual(
            [url for url in opened + refused if probe_refusal(url, domain) is None],
            opened,
        )


if __name__ == "__main__":
    unittest.main()
