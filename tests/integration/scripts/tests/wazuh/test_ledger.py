# covers: scripts/tests/wazuh/ledger.sh scripts/tests/wazuh/summary.sh
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

SCRIPTS = PROJECT_ROOT / "scripts/tests/wazuh"
COMMAND = Path(__file__).parent / "fixtures/gh.sh"
OURS, FORK = 11, 22
PAGE = 100


def artifact(run: int, day: int, **changes: object) -> dict:
    """
    Args:
        run: the run that left it.
        day: the day it did.
        changes: ``expired``, the ``branch`` or the ``repository`` of the run.

    Returns:
        An artifact as GitHub lists it.
    """
    return {
        "expired": changes.get("expired", False),
        "created_at": f"2026-12-{day:02}T01:00:00Z",
        "workflow_run": {
            "id": run,
            "head_branch": changes.get("branch", "main"),
            "head_repository_id": changes.get("repository", OURS),
        },
    }


class ScriptCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        commands = self.folder / "bin"
        commands.mkdir()
        shutil.copy(COMMAND, commands / "gh")
        (commands / "gh").chmod(0o755)
        self.path = f"{commands}:{os.environ['PATH']}"

    def run_script(self, name: str, **given: object) -> str:
        environment = {name: str(value) for name, value in given.items()}
        return subprocess.run(
            ["bash", str(SCRIPTS / name)],
            env={"PATH": self.path, **environment},
            capture_output=True,
            text=True,
            check=True,
        ).stdout


class TestWhatEarlierRunsProved(ScriptCase):
    def load(self, *artifacts: dict) -> dict | None:
        """
        Returns:
            The ledger the script chose, ``None`` when it left none.
        """
        listed = self.folder / "artifacts.json"
        pages = [
            json.dumps({"artifacts": artifacts[start : start + PAGE]})
            for start in range(0, len(artifacts) or 1, PAGE)
        ]
        listed.write_text("\n".join(pages))
        path = self.folder / "earlier/ledger.json"
        self.run_script(
            "ledger.sh",
            ARTIFACTS=listed,
            GH_TOKEN="none",
            GITHUB_REPOSITORY="acme/core",
            GITHUB_REPOSITORY_ID=OURS,
            WAZUH_PROOF_ARTIFACT="proof",
            WAZUH_BASE_BRANCH="main",
            WAZUH_LEDGER=path,
        )
        if not path.exists():
            return None
        with path.open(encoding="utf-8") as held:
            return json.load(held)

    def test_the_newest_run_of_the_base_branch_counts(self) -> None:
        found = self.load(artifact(1, 3), artifact(2, 9), artifact(3, 5))
        self.assertEqual({"run": 2}, found)

    def test_no_other_run_is_trusted(self) -> None:
        for changes in (
            {"repository": FORK},
            {"branch": "feature/x"},
            {"expired": True},
        ):
            with self.subTest(changes=changes):
                other = artifact(2, 9, **changes)
                self.assertEqual({"run": 1}, self.load(artifact(1, 3), other))

    def test_a_page_full_of_other_runs_does_not_hide_the_proof(self) -> None:
        others = [artifact(run, 9, branch="feature/x") for run in range(PAGE)]
        older = artifact(200, 1)
        self.assertEqual({"run": 100}, self.load(older, *others, artifact(PAGE, 3)))

    def test_the_first_run_ever_starts_without_a_proof(self) -> None:
        self.assertIsNone(self.load())


class TestTheProvenTiersOnThePageOfTheRun(ScriptCase):
    def show(self) -> str:
        page = self.folder / "page.md"
        page.write_text("")
        self.run_script(
            "summary.sh", WAZUH_OUT_DIR=self.folder, GITHUB_STEP_SUMMARY=page
        )
        with page.open(encoding="utf-8") as held:
            return held.read()

    def test_lines_nobody_read_are_not_proven(self) -> None:
        self.assertIn("not proven", self.show())
        (self.folder / "proven-tiers.md").write_text("| a table |\n")
        self.assertEqual("| a table |\n", self.show())


if __name__ == "__main__":
    unittest.main()
