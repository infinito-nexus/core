# covers: meta/categories.yml meta/distros.yml roles/**
from __future__ import annotations

import tempfile
import unittest
import unittest.mock
from pathlib import Path

from utils.roles.lifecycle import ENVELOPE_KEY
from utils.roles.mapping import ROLE_FILE_PLAYWRIGHT_SPEC
from utils.roles.playwright_coverage import classify, specs_by_role

ROLE = "web-app-demo"
SPEC = "playwright.spec.js"


class TestSpecsByRole(unittest.TestCase):
    def test_every_spec_is_keyed_by_the_role_that_ships_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            roles_dir = Path(tmp)
            spec = roles_dir / ROLE / ROLE_FILE_PLAYWRIGHT_SPEC
            spec.parent.mkdir(parents=True)
            spec.write_text("")
            (spec.parent / "helper.js").write_text("")
            self.assertEqual({ROLE: ["helper.js", spec.name]}, specs_by_role(roles_dir))


def _classify_unswept_alpha_role(envelope: str):
    with tempfile.TemporaryDirectory() as tmp:
        roles_dir = Path(tmp)
        meta = roles_dir / ROLE / "meta"
        meta.mkdir(parents=True)
        (meta / "services.yml").write_text("demo:\n  lifecycle: alpha\n")
        with unittest.mock.patch.dict("os.environ", {ENVELOPE_KEY: envelope}):
            return classify({ROLE: [SPEC]}, {}, {}, roles_dir)


class TestClassifyFollowsTheSweepEnvelope(unittest.TestCase):
    def test_a_role_outside_the_run_envelope_is_excluded(self) -> None:
        coverage = _classify_unswept_alpha_role("beta rc stable")
        self.assertEqual([], coverage.uncovered)
        self.assertEqual([(ROLE, SPEC)], [(e.role, e.spec) for e in coverage.excluded])

    def test_negative_control_a_role_inside_the_envelope_is_uncovered(self) -> None:
        coverage = _classify_unswept_alpha_role("alpha beta rc stable")
        self.assertEqual([(ROLE, SPEC)], coverage.uncovered)
        self.assertEqual([], coverage.excluded)


if __name__ == "__main__":
    unittest.main()
