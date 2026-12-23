from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.entity.name import entity_name
from utils.roles.mapping import ROLE_FILE_META_VOLUMES

from .test_workspace_order import (
    CATALOGS,
    LOCAL_INCUS,
    PARTNERS,
    STATE_VOLUME,
    TEST_ENV,
    configured_order,
    e2e_surveys,
    render,
    sourced,
)
from .test_workspace_tfvars import BRANCH, DRILL, FAKE_DRILL, OWNER, PASS, applied

DUMPED = ("web-app-semaphore", "web-app-keycloak")
GENERATION = "20261216T000000"
DUMP_VOLUME = "postgres_data"


def deployed_volume_name(role: str, entry: dict) -> str:
    """
    Args:
        role: the role whose state volume is named.
        entry: its ``meta/volumes.yml`` entry.

    Returns:
        The docker volume name baudolo writes the generation folder under.
    """
    path = PROJECT_ROOT / "roles/svc-bkp-volume-2-local/lookup_plugins/backup_volume.py"
    spec = spec_from_file_location("backup_volume", str(path))
    module = module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module.deployed_volume_name(role, STATE_VOLUME, entry)


def workspace_env() -> dict[str, str]:
    """
    Returns:
        The variables the rendered test.env hands a stack with workspaces.
    """
    return sourced(render(read_text(str(TEST_ENV)), LOCAL_INCUS))


def generation(repo: Path, env: dict[str, str], drop: str | None) -> None:
    """
    Args:
        repo: the repository directory the generation is written into.
        env: the rendered test.env.
        drop: a dump or volume name the generation leaves out.
    """
    sql = repo / GENERATION / DUMP_VOLUME / "sql"
    sql.mkdir(parents=True)
    for name in env["BKP_TEST_WORKSPACE_DUMPS"].split(","):
        if name != drop:
            (sql / f"{name}.backup.sql.gz").write_bytes(b"dump")
    for name in env["BKP_TEST_WORKSPACE_VOLUMES"].split(","):
        if name != drop:
            (repo / GENERATION / name / "files").mkdir(parents=True)


def run(scratch: Path, env: dict[str, str], *args: str) -> tuple[int, list[list[str]]]:
    """
    Args:
        scratch: the directory the script, the fake drill, the state and the
            repository sit in.
        env: the rendered test.env.
        args: the pass action and its arguments.

    Returns:
        The exit code of the pass and the drill calls it made, in order.
    """
    (scratch / "pass.sh").write_text(read_text(str(PASS)), encoding="utf-8")
    (scratch / "drill.py").write_text(read_text(str(FAKE_DRILL)), encoding="utf-8")
    state = scratch / "state"
    state.mkdir(exist_ok=True)
    log = scratch / f"{args[0]}.jsonl"
    log.touch()
    finished = subprocess.run(
        ["bash", str(scratch / "pass.sh"), *args],
        env={
            "PATH": os.environ["PATH"],
            "BKP_TEST_PYTHON": sys.executable,
            "BKP_TEST_HEALTH_TIMEOUT": "1",
            "BKP_TEST_WORKSPACE_DIR": str(state),
            "BKP_TEST_WORKSPACE_CATALOGS": CATALOGS,
            "BKP_TEST_WORKSPACE_ORDER": json.dumps(configured_order()),
            "BKP_TEST_WORKSPACE_DUMPS": env["BKP_TEST_WORKSPACE_DUMPS"],
            "BKP_TEST_WORKSPACE_VOLUMES": env["BKP_TEST_WORKSPACE_VOLUMES"],
            "REPO_DIR": str(scratch / "repo"),
            "NEWEST_GENERATION": GENERATION,
            "FAKE_DRILL_LOG": str(log),
            "FAKE_DRILL_REAL": str(DRILL),
            "FAKE_DRILL_FAIL": "[]",
            "FAKE_DRILL_OWNER": OWNER,
            "FAKE_DRILL_BRANCH": BRANCH,
            "FAKE_DRILL_TEMPLATES": json.dumps(sorted(e2e_surveys())),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    lines = log.read_text(encoding="utf-8").splitlines()  # nocheck: cache-read
    return finished.returncode, [json.loads(line) for line in lines]


class TestWorkspaceGeneration(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.scratch = Path(scratch.name)
        self.env = workspace_env()

    def proved(self, drop: str | None) -> tuple[int, list[str]]:
        """
        Args:
            drop: a dump or volume name the generation leaves out.

        Returns:
            The exit code of ``pass.sh prove`` and the workspaces its step 5
            applied; the fake drill writes no task log, so a pass past step 3
            still fails at the tofu plan check.
        """
        code, _ = run(self.scratch, self.env, "prepare")
        self.assertEqual(code, 0)
        generation(self.scratch / "repo", self.env, drop)
        code, calls = run(self.scratch, self.env, "prove", "0")
        return code, applied(calls)

    def test_test_env_names_the_state_volumes_baudolo_writes(self) -> None:
        expected = set()
        for role in PARTNERS:
            volumes = load_yaml_any(
                str(PROJECT_ROOT / "roles" / role / ROLE_FILE_META_VOLUMES)
            )
            if STATE_VOLUME in volumes:
                expected.add(deployed_volume_name(role, volumes[STATE_VOLUME]))
        self.assertEqual(
            set(self.env["BKP_TEST_WORKSPACE_VOLUMES"].split(",")), expected
        )
        self.assertEqual(
            self.env["BKP_TEST_WORKSPACE_DUMPS"].split(","),
            [entity_name(consumer) for consumer in DUMPED],
        )

    def test_a_complete_generation_passes_step_three(self) -> None:
        _, workspaces = self.proved(None)
        self.assertEqual(len(workspaces), 2)

    def test_negative_control_a_missing_part_fails_step_three(self) -> None:
        parts = [
            *self.env["BKP_TEST_WORKSPACE_DUMPS"].split(","),
            *self.env["BKP_TEST_WORKSPACE_VOLUMES"].split(","),
        ]
        for part in parts:
            with self.subTest(part=part):
                self.setUp()
                code, workspaces = self.proved(part)
                self.assertEqual(code, 1)
                self.assertEqual(workspaces, [])


if __name__ == "__main__":
    unittest.main()
