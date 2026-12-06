"""A run with ``custom_roles`` on publishes nothing the private roles reach.

``::add-mask::`` hides the declared source values in the live log only. The
artifacts a deploy row uploads (rescue diagnostics, the generated inventory,
Playwright traces) and the failure issues the orchestrator opens carry the
private roles' configuration and content verbatim, so every one of them must
stay off while ``inputs.custom_roles`` is on.
"""

from __future__ import annotations

import unittest
from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from pathlib import Path

WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"
PULL_ACTION = ".github/actions/custom-roles"
UPLOAD_ACTION = "actions/upload-artifact"
GUARD = "!inputs.custom_roles"


def _workflow(path: Path) -> dict:
    data = load_yaml_any(str(path), default_if_missing={})
    return data if isinstance(data, dict) else {}


def _jobs(workflow: dict) -> dict:
    jobs = workflow.get("jobs")
    return jobs if isinstance(jobs, dict) else {}


def _declares_custom_roles(workflow: dict) -> bool:
    triggers = workflow.get("on", workflow.get(True))
    call = triggers.get("workflow_call") if isinstance(triggers, dict) else None
    inputs = call.get("inputs") if isinstance(call, dict) else None
    return isinstance(inputs, dict) and "custom_roles" in inputs


def _guarded(condition: object) -> bool:
    text = str(condition or "").strip()
    text = text.removeprefix("${{").removesuffix("}}")
    return GUARD in (part.strip() for part in text.split("&&"))


def _uploads_after_pull(job: dict) -> list[dict]:
    steps = job.get("steps") if isinstance(job.get("steps"), list) else []
    pulls = [
        index
        for index, step in enumerate(steps)
        if str(step.get("uses", "")).endswith(PULL_ACTION)
    ]
    if not pulls:
        return []
    return [
        step
        for step in steps[pulls[0] + 1 :]
        if str(step.get("uses", "")).startswith(UPLOAD_ACTION)
    ]


def _unguarded_uploads() -> tuple[list[str], int]:
    offenders: list[str] = []
    checked = 0
    for path in sorted(WORKFLOWS.glob("*.yml")):
        for name, job in _jobs(_workflow(path)).items():
            for step in _uploads_after_pull(job):
                checked += 1
                if not _guarded(step.get("if")):
                    offenders.append(f"{path.name}:{name}:{step.get('name')}")
    return offenders, checked


def _unguarded_issue_writers() -> tuple[list[str], int]:
    offenders: list[str] = []
    checked = 0
    for path in sorted(WORKFLOWS.glob("*.yml")):
        workflow = _workflow(path)
        if not _declares_custom_roles(workflow):
            continue
        for name, job in _jobs(workflow).items():
            permissions = job.get("permissions")
            if not isinstance(permissions, dict):
                continue
            if permissions.get("issues") != "write":
                continue
            checked += 1
            if not _guarded(job.get("if")):
                offenders.append(f"{path.name}:{name}")
    return offenders, checked


class TestCustomRolesPublishNothing(unittest.TestCase):
    def test_no_upload_after_the_pull_runs_with_custom_roles(self) -> None:
        offenders, checked = _unguarded_uploads()
        self.assertGreater(
            checked,
            0,
            "no upload follows a custom-roles pull; the guard passes vacuously",
        )
        self.assertEqual(
            offenders,
            [],
            f"guard every upload-artifact step after the custom-roles pull with "
            f"`{GUARD}` in its if:",
        )

    def test_no_job_opens_issues_with_custom_roles(self) -> None:
        offenders, checked = _unguarded_issue_writers()
        self.assertGreater(
            checked,
            0,
            "no issue-writing job in a custom_roles workflow; the guard passes "
            "vacuously",
        )
        self.assertEqual(
            offenders,
            [],
            f"guard every issues: write job of a custom_roles workflow with "
            f"`{GUARD}` in its if:",
        )

    def test_the_guard_reads_the_conjunct_not_a_substring(self) -> None:
        self.assertTrue(_guarded("${{ always() && !inputs.custom_roles }}"))
        self.assertFalse(_guarded("${{ always() || !inputs.custom_roles }}"))
        self.assertFalse(_guarded("${{ always() && inputs.custom_roles }}"))


if __name__ == "__main__":
    unittest.main()
