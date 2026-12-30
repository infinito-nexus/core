# covers: meta/categories.yml meta/distros.yml roles/web-app-email/vars/main.yml roles/web-app-keycloak/vars/main.yml
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
import unittest.mock as mock
from pathlib import Path
from typing import TYPE_CHECKING

import cli.meta.roles.lifecycle.wave.__main__ as wave_cli
from cli.meta.roles.lifecycle.evidence.__main__ import main as evidence
from tests.unit.python.utils.roles.lifecycle_evidence import _scenario
from utils.roles.lifecycle_evidence.wave.apply import WaveError, rewrite_lifecycle
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.meta_lookup import get_role_lifecycle

if TYPE_CHECKING:
    from collections.abc import Callable

REPO = "owner/repo"


def _green() -> str:
    return ""


def _fresh(path: Path) -> str:
    with path.open(encoding="utf-8") as handle:
        return handle.read()


class TestRewriteLifecycle(unittest.TestCase):
    def test_only_the_primary_entity_moves_and_every_other_byte_stays(self) -> None:
        text = (
            "db:\n  lifecycle: beta\nx:\n  image: y # pin\n  lifecycle: beta # kept\n"
        )
        self.assertEqual(
            rewrite_lifecycle(text, "x", "beta", "rc"),
            "db:\n  lifecycle: beta\nx:\n  image: y # pin\n  lifecycle: rc # kept\n",
        )

    def test_the_stage_form_moves(self) -> None:
        text = "x:\n  lifecycle:\n    stage: rc\n"
        self.assertEqual(
            rewrite_lifecycle(text, "x", "rc", "stable"),
            "x:\n  lifecycle:\n    stage: stable\n",
        )

    def test_a_stage_that_does_not_match_refuses(self) -> None:
        with self.assertRaises(WaveError):
            rewrite_lifecycle("x:\n  lifecycle: alpha\n", "x", "beta", "rc")


class TestWave(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.roles_dir = self.base / "roles"
        inventory = self.base / "inventory.yml"
        recorded = self.base / "recorded.json"
        recorded.write_text(
            json.dumps(_scenario.build(self.roles_dir, inventory)), encoding="utf-8"
        )
        self.plan = self.base / "plan.json"
        previous = self.base / "previous.json"
        previous.write_text(
            json.dumps(_scenario.previous_plan(_scenario.REPEATED)), encoding="utf-8"
        )
        with contextlib.redirect_stdout(io.StringIO()):
            evidence(
                [
                    "--roles-dir",
                    str(self.roles_dir),
                    "--runs",
                    str(_scenario.N),
                    "--inventory",
                    str(inventory),
                    "--production-domain",
                    _scenario.DOMAIN,
                    "--agent-accounts",
                    "--recorded",
                    str(recorded),
                    "--previous-plan",
                    str(previous),
                    "--plan-out",
                    str(self.plan),
                ]
            )
        self.commits = self.base / "commits.tsv"
        self.body = self.base / "body.md"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def _alpha_promoted(self) -> str:
        text = _fresh(self.roles_dir / "web-app-alpha" / ROLE_FILE_META_SERVICES)
        return "lifecycle-reference: alpha" if "lifecycle: beta" in text else ""

    def _run(self, guard: Callable[[], str]) -> None:
        with (
            contextlib.redirect_stdout(io.StringIO()),
            mock.patch.object(wave_cli, "guard_runner", lambda _cmd, _cwd: guard),
        ):
            wave_cli.main(
                [
                    "--plan",
                    str(self.plan),
                    "--roles-dir",
                    str(self.roles_dir),
                    "--repo",
                    REPO,
                    "--guard-tests",
                    "lint",
                    "--commits-out",
                    str(self.commits),
                    "--body-out",
                    str(self.body),
                ]
            )

    def _stages(self) -> dict[str, str]:
        return {
            role: get_role_lifecycle(self.roles_dir / role, role_name=role)
            for role in _scenario.EXPECTED
        }

    def test_a_green_guard_commits_one_change_per_role(self) -> None:
        before = self._stages()
        self._run(_green)
        expected = {**_scenario.EXPECTED, **_scenario.DEMOTED}
        moved = {r: s for r, s in expected.items() if s is not None}
        self.assertEqual(self._stages(), {**before, **moved})
        rows = [line.split("\t") for line in _fresh(self.commits).splitlines()]
        self.assertEqual(sorted(row[0] for row in rows), sorted(moved))
        self.assertTrue(all(row[2].startswith(f"chore({row[0]}):") for row in rows))

    def test_the_body_links_each_role_evidence(self) -> None:
        self._run(_green)
        body = _fresh(self.body)
        self.assertIn("<https://ci/run/3/web-app-alpha>", body)
        self.assertIn("<https://tag/v1.0.0>", body)
        self.assertIn("<https://pr/7>", body)

    def test_a_rule_failing_for_one_promotion_holds_back_only_that_role(self) -> None:
        before = self._stages()
        self._run(self._alpha_promoted)
        stages = self._stages()
        self.assertEqual(stages["web-app-alpha"], before["web-app-alpha"])
        self.assertEqual(stages["web-app-candidate"], "stable")
        self.assertIn("lifecycle-reference: alpha", _fresh(self.body))

    def test_a_wave_without_changes_writes_no_commit(self) -> None:
        plan = json.loads(_fresh(self.plan))
        for verdict in plan["verdicts"]:
            verdict["proposed"] = None
        self.plan.write_text(json.dumps(plan))
        self._run(_green)
        self.assertEqual(_fresh(self.commits), "")


if __name__ == "__main__":
    unittest.main()
