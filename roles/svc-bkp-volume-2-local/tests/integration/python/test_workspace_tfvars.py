from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_VOLUMES,
    ROLE_FILE_VARS_MAIN,
)

from .test_workspace_order import (
    CATALOG_VOLUME,
    CATALOGS,
    E2E_PROVIDER,
    LOCAL_INCUS,
    ROLE,
    SEMAPHORE_FILES,
    TEST_ENV,
    configured_order,
    e2e_surveys,
    render,
    sourced,
)

WORKSPACE_FILES = ROLE / "tests" / "e2e" / "cli" / "workspace"
PASS = WORKSPACE_FILES / "pass.sh"
DRILL = WORKSPACE_FILES / "drill.py"
FAKE_DRILL = Path(__file__).resolve().parent / "_fake_drill.py"
SEMAPHORE_VARS = load_yaml_str(
    read_text(str(SEMAPHORE_FILES.parent / ROLE_FILE_VARS_MAIN))
)
OWNER = SEMAPHORE_VARS["SEMAPHORE_WORKSPACES_GITEA_OWNER"]
BRANCH = SEMAPHORE_VARS["SEMAPHORE_WORKSPACES_REPOSITORY_BRANCH"]
PROVISION_RUNNER = "provision-runner"
CATALOGS_VAR = "BKP_TEST_WORKSPACE_CATALOGS"
STEP_TWO_LINE = (
    f'drill task "${{STATE}}/result-${{IDS[0]}}.json" '
    f'"provision-{E2E_PROVIDER} ws-${{IDS[0]}}" "${{STATE}}/provision-before.log"'
)
STEP_ONE_ECHO = 'echo "workspace drill: step 1 '
COMMIT_CALL = "drill order "
CREATE_CALL = "drill repository create "
SECOND_CREATE = (
    f'    drill repository create "${{STATE}}/result-${{IDS[1]}}.json" '
    f'"provision-{E2E_PROVIDER} ws-${{IDS[1]}}"\n'
)
KEEP_GOING = re.compile(r' \|\| left\+=\("[^"]*"\)')
KEEP_FOR_RETRY = '|| kept="${IDS[0]}"'
DELETE_PAST_FAILED_DESTROY = '|| left+=("the server of ${IDS[0]}")'
NO_COMMIT = (
    "prepare provisions in step 2 without committing the tfvars file of the order"
)
LATE_COMMIT = "prepare commits the tfvars file of the order after step 2"
NO_REPOSITORY = "prepare commits into a repository it never created"
MISSING_REPOSITORY = "prepare leaves a workspace without its repository"
SKIPPED_DESTROY = "a failed step of the cleanup skips a workspace destroy"
HIDDEN_FAILURE = "the cleanup reports success although a step failed"
RETRY_DELETED = "the cleanup deletes what a retried server destroy needs"
OTHER_LEFT = "the cleanup leaves another workspace behind"


def run_pass(
    source: str, scratch: Path, action: str, failing: list[str]
) -> tuple[subprocess.CompletedProcess, list[list[str]]]:
    """Args:
        source: a workspace pass script.
        scratch: the directory the script, the fake drill and the state sit
            in; ``prepare`` and ``cleanup`` of one scratch share the state.
        action: the pass action.
        failing: the start of the drill calls that exit 1.

    Returns:
        The finished pass and the drill calls it made, in order.
    """
    script = scratch / "pass.sh"
    script.write_text(source, encoding="utf-8")
    (scratch / "drill.py").write_text(read_text(str(FAKE_DRILL)), encoding="utf-8")
    state = scratch / "state"
    state.mkdir(exist_ok=True)
    log = scratch / f"{action}.jsonl"
    log.touch()
    env = {
        "PATH": os.environ["PATH"],
        "BKP_TEST_PYTHON": sys.executable,
        "BKP_TEST_HEALTH_TIMEOUT": "1",
        "BKP_TEST_WORKSPACE_DIR": str(state),
        CATALOGS_VAR: CATALOGS,
        "BKP_TEST_WORKSPACE_ORDER": json.dumps(configured_order()),
        "FAKE_DRILL_LOG": str(log),
        "FAKE_DRILL_REAL": str(DRILL),
        "FAKE_DRILL_FAIL": json.dumps(failing),
        "FAKE_DRILL_OWNER": OWNER,
        "FAKE_DRILL_BRANCH": BRANCH,
        "FAKE_DRILL_TEMPLATES": json.dumps(sorted(e2e_surveys())),
    }
    finished = subprocess.run(
        ["bash", str(script), action],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    lines = log.read_text(encoding="utf-8").splitlines()  # nocheck: cache-read
    return finished, [json.loads(line) for line in lines]


def applied(calls: list[list[str]]) -> list[str]:
    """Args:
        calls: the drill calls of a pass.

    Returns:
        The workspaces ``workspace apply`` ran for, in order.
    """
    return [call[2] for call in calls if call[:2] == ["workspace", "apply"]]


def prepare_findings(calls: list[list[str]], state: Path) -> list[str]:
    """Args:
        calls: the drill calls of ``pass.sh prepare``.
        state: its state directory.

    Returns:
        One message per reason step 2 would find no tfvars file of the order
        in the repository of the first workspace, empty when ``prepare``
        creates that exact repository and commits the file before step 2.
    """
    workspaces = applied(calls)
    result = f"{state}/result-{workspaces[0]}.json"
    template = f"provision-{E2E_PROVIDER} ws-{workspaces[0]}"
    catalog = f"{CATALOGS}/{E2E_PROVIDER}.json"
    step_two = next(
        index
        for index, call in enumerate(calls)
        if call[:3] == ["task", result, template]
    )
    commits = [
        index
        for index, call in enumerate(calls)
        if call[:4] == ["order", result, template, catalog]
    ]
    if not commits:
        return [NO_COMMIT]
    created = [
        call[-1] for call in calls[: commits[0]] if call[:2] == ["repository", "create"]
    ]
    findings = []
    if commits[0] > step_two:
        findings.append(LATE_COMMIT)
    if calls[commits[0]][-1] not in created:
        findings.append(NO_REPOSITORY)
    if {f"{OWNER}/ws-{workspace}" for workspace in workspaces} - set(created):
        findings.append(MISSING_REPOSITORY)
    return findings


def cleanup_findings(
    calls: list[list[str]],
    finished: subprocess.CompletedProcess,
    workspaces: list[str],
) -> list[str]:
    """Args:
        calls: the drill calls of ``pass.sh cleanup`` whose repository
            deletes fail.
        finished: the finished cleanup.
        workspaces: the workspaces ``prepare`` applied.

    Returns:
        One message per reason the failed delete leaks a workspace or goes
        unreported, empty when every step ran and the cleanup failed.
    """
    destroyed = {call[2] for call in calls if call[:2] == ["workspace", "destroy"]}
    findings = []
    if set(workspaces) - destroyed:
        findings.append(SKIPPED_DESTROY)
    if finished.returncode == 0:
        findings.append(HIDDEN_FAILURE)
    return findings


def retry_findings(
    calls: list[list[str]],
    finished: subprocess.CompletedProcess,
    workspaces: list[str],
    state: Path,
) -> list[str]:
    """Args:
        calls: the drill calls of ``pass.sh cleanup`` whose server destroy
            of the first workspace fails.
        finished: the finished cleanup.
        workspaces: the workspaces ``prepare`` applied.
        state: the state directory of the pass.

    Returns:
        One message per reason a retried server destroy could not run or
        the cleanup hides the failure, empty when the first workspace keeps
        its repository and workspace while the others are cleaned.
    """
    made = {tuple(call[:3]) for call in calls}

    def cleaned(workspace: str) -> set[tuple[str, str, str]]:
        return {
            ("repository", "delete", f"{state}/result-{workspace}.json"),
            ("workspace", "destroy", workspace),
        }

    findings = []
    if made & cleaned(workspaces[0]):
        findings.append(RETRY_DELETED)
    if any(not cleaned(workspace) <= made for workspace in workspaces[1:]):
        findings.append(OTHER_LEFT)
    if finished.returncode == 0:
        findings.append(HIDDEN_FAILURE)
    return findings


class TestWorkspaceTfvars(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)

    def prepared(self, source: str) -> list[str]:
        finished, calls = run_pass(source, self.scratch, "prepare", [])
        self.assertEqual(finished.returncode, 0, finished.stderr)
        return prepare_findings(calls, self.scratch / "state")

    def destroy_failure(
        self, source: str
    ) -> tuple[subprocess.CompletedProcess, list[str], list[str]]:
        _, calls = run_pass(source, self.scratch, "prepare", [])
        workspaces = applied(calls)
        state = self.scratch / "state"
        failing = [
            "task",
            f"{state}/result-{workspaces[0]}.json",
            f"destroy-{E2E_PROVIDER} ws-{workspaces[0]}",
        ]
        finished, cleaned = run_pass(source, self.scratch, "cleanup", failing)
        findings = retry_findings(cleaned, finished, workspaces, state)
        return finished, findings, workspaces

    def test_the_pass_creates_the_repository_and_commits_the_order_before_step_two(
        self,
    ) -> None:
        self.assertEqual(self.prepared(read_text(str(PASS))), [])

    def test_negative_control_the_base_pass_provisions_without_a_tfvars_file(
        self,
    ) -> None:
        source = read_text(str(PASS))
        base = "".join(
            line
            for line in source.splitlines(keepends=True)
            if not line.strip().startswith((COMMIT_CALL, CREATE_CALL))
        )
        self.assertNotEqual(base, source)
        self.assertEqual(self.prepared(base), [NO_COMMIT])

    def test_negative_control_a_commit_after_step_two_is_reported(self) -> None:
        lines = read_text(str(PASS)).splitlines(keepends=True)
        commit = next(line for line in lines if line.strip().startswith(COMMIT_CALL))
        moved = [line for line in lines if line is not commit]
        step_two = next(
            index for index, line in enumerate(moved) if line.strip() == STEP_TWO_LINE
        )
        moved.insert(step_two + 1, commit)
        self.assertEqual(self.prepared("".join(moved)), [LATE_COMMIT])

    def test_negative_control_a_commit_into_another_created_repository_is_reported(
        self,
    ) -> None:
        planted = []
        for line in read_text(str(PASS)).splitlines(keepends=True):
            if line.strip().startswith(STEP_ONE_ECHO):
                planted.append(SECOND_CREATE)
            if not line.strip().startswith(CREATE_CALL):
                planted.append(line)
        self.assertIn(SECOND_CREATE, planted)
        self.assertEqual(
            self.prepared("".join(planted)), [NO_REPOSITORY, MISSING_REPOSITORY]
        )

    def test_a_failed_repository_delete_still_destroys_every_workspace(
        self,
    ) -> None:
        source = read_text(str(PASS))
        _, calls = run_pass(source, self.scratch, "prepare", [])
        finished, cleaned = run_pass(
            source, self.scratch, "cleanup", ["repository", "delete"]
        )
        self.assertEqual(cleanup_findings(cleaned, finished, applied(calls)), [])
        self.assertIn("FAIL: workspace drill: the cleanup left", finished.stdout)

    def test_negative_control_a_cleanup_that_stops_at_the_failed_delete(
        self,
    ) -> None:
        source = read_text(str(PASS))
        planted = KEEP_GOING.sub("", source)
        self.assertNotEqual(planted, source)
        _, calls = run_pass(planted, self.scratch, "prepare", [])
        finished, cleaned = run_pass(
            planted, self.scratch, "cleanup", ["repository", "delete"]
        )
        self.assertEqual(
            cleanup_findings(cleaned, finished, applied(calls)), [SKIPPED_DESTROY]
        )

    def test_a_failed_server_destroy_keeps_its_workspace_for_a_retry(self) -> None:
        finished, findings, workspaces = self.destroy_failure(read_text(str(PASS)))
        self.assertEqual(findings, [])
        self.assertIn(
            f"the server, repository and workspace of {workspaces[0]}", finished.stdout
        )

    def test_negative_control_a_cleanup_that_deletes_past_a_failed_server_destroy(
        self,
    ) -> None:
        source = read_text(str(PASS))
        planted = source.replace(KEEP_FOR_RETRY, DELETE_PAST_FAILED_DESTROY, 1)
        self.assertNotEqual(planted, source)
        _, findings, _ = self.destroy_failure(planted)
        self.assertEqual(findings, [RETRY_DELETED])

    def test_test_env_hands_the_pass_the_provision_runner_catalogs(self) -> None:
        env = sourced(render(read_text(str(TEST_ENV)), LOCAL_INCUS))
        self.assertEqual(env[CATALOGS_VAR], CATALOGS)
        application, name = CATALOG_VOLUME
        volumes = load_yaml_any(
            str(PROJECT_ROOT / "roles" / application / ROLE_FILE_META_VOLUMES)
        )
        services = {mount["service"] for mount in volumes[name]["mounts"]}
        self.assertIn(PROVISION_RUNNER, services)

    def test_negative_control_another_volume_fails_the_render(self) -> None:
        source = read_text(str(TEST_ENV))
        application, name = CATALOG_VOLUME
        cases = {
            "volume": source.replace(f"'{name}'", "'semaphore_runner_tmp'", 1),
            "role": source.replace(
                f"lookup('volume', '{application}'",
                "lookup('volume', 'web-app-openbao'",
                1,
            ),
        }
        for label, planted in cases.items():
            with self.subTest(planted=label):
                self.assertNotEqual(planted, source)
                with self.assertRaisesRegex(
                    AssertionError, "test.env.j2 reads the volume"
                ):
                    render(planted, LOCAL_INCUS)


if __name__ == "__main__":
    unittest.main()
