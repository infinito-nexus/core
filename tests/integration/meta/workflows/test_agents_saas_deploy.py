# covers: .github/workflows/call-test-agents-saas.yml .github/workflows/call-test-agents-local.yml
"""A row of ``call-test-agents-saas.yml`` deploys one round of one part.

The deploy step without a variant runs every round of the bundle, and without
apps it deploys the whole bundle in each, which no job has the time for.
"""

from __future__ import annotations

import re
import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar, trust_as_template

from cli.meta.ci import agents_parts, matrix, slots
from tests.utils import PROJECT_ROOT
from tests.utils.ci.matrix import init_vars, render
from utils.cache.yaml import load_yaml_any
from utils.github.variant import axes
from utils.inventory.bundle_apps import resolve

WORKFLOW = PROJECT_ROOT / ".github" / "workflows" / "call-test-agents-saas.yml"
SKIP = "test_e2e_playwright_skip_roles"
_REFERENCE = re.compile(r"\bmatrix\.(\w+)")
_PLAYED = re.compile(r"matrix\.(\w+) == '(\w+)'")
_BUNDLE = re.compile(
    r'make compose-deploy bundles=agents apps="([^"]+)" variant=(\d+)$'
)


def _rows() -> list[dict[str, str]]:
    """Return one matrix entry per place of the bundle, as the builder emits it."""
    entries = axes.assign(
        agents_parts.held(
            {"name": role, "variant": variant, "modes": ("compose",)}
            for role, variant in sorted(agents_parts.places())
        ),
        sweep=0,
        network_input="clearnet",
        distros=axes.DISTROS,
        filesystems=axes.FILESYSTEMS,
    )
    return [
        {key: value for key, value in entry.items() if key not in matrix.DROPPED}
        for entry in agents_parts.placed(entries)
    ]


def _played(job: dict) -> tuple[str, str]:
    """Return the matrix key and the part a job plays the agent scenarios on."""
    [step] = [s for s in job["steps"] if "cli.agents.scenarios" in str(s.get("run"))]
    return _PLAYED.search(step["if"]).groups()


class TestAgentsSaasDeploy(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.jobs = load_yaml_any(str(WORKFLOW))["jobs"]
        cls.job = cls.jobs["integrate"]
        cls.rows = _rows()

    def _skipped(self, row: dict[str, str], running: list[str]) -> list[str]:
        templar = Templar(loader=DataLoader())
        expression = trust_as_template(init_vars(self.job, row)[SKIP])
        templar.available_variables = {"APPLICATIONS_WHITELIST": running}
        return templar.template(expression)

    def test_a_row_deploys_the_part_that_holds_it_at_its_variant(self) -> None:
        bundle = set(resolve(["agents"]))
        steps = [str(step.get("run")).strip() for step in self.job["steps"]]
        for row in self.rows:
            with self.subTest(row=f"{row['apps']}#{row['variant']}"):
                [found] = filter(None, (_BUNDLE.search(render(s, row)) for s in steps))
                apps = tuple(found[1].split(","))
                self.assertLess(set(apps), bundle)
                self.assertEqual(found[2], row["variant"])
                place = agents_parts.places()[row["apps"], int(row["variant"])]
                self.assertEqual(apps, place.apps)

    def test_no_row_falls_behind_the_first_chunk(self) -> None:
        [step] = [
            s for s in self.jobs["discover"]["steps"] if s.get("id") == "discover"
        ]
        fallback = re.search(r"\|\| '(\d+)'", step["env"]["INFINITO_CI_CHUNK_SIZE"])
        self.assertGreaterEqual(int(fallback[1]), slots.MATRIX_JOB_CAP)

    def test_the_specs_of_the_app_run_when_it_is_deployed_alone(self) -> None:
        [row] = [
            r for r in self.rows if (r["apps"], r["variant"]) == ("web-app-gitea", "0")
        ]
        part = row["bundle_apps"].split(",")
        self.assertEqual(self._skipped(row, ["web-app-gitea"]), [])
        self.assertEqual(self._skipped(row, part), part)

    def test_the_scenarios_play_on_the_part_the_local_run_plays_them_on(self) -> None:
        local = load_yaml_any(str(agents_parts.WORKFLOW))["jobs"][agents_parts.JOB]
        _, part = _played(local)
        key, wanted = _played(self.job)
        playing = [row for row in self.rows if row[key] == wanted]
        self.assertTrue(playing)
        for row in self.rows:
            with self.subTest(row=f"{row['apps']}#{row['variant']}"):
                place = agents_parts.places()[row["apps"], int(row["variant"])]
                self.assertEqual(row in playing, place.name == part)

    def test_every_matrix_key_the_job_reads_is_emitted(self) -> None:
        read = set(_REFERENCE.findall(str(self.job)))
        self.assertEqual(sorted(read - set(self.rows[0])), [])


if __name__ == "__main__":
    unittest.main()
