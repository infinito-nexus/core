from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, StrictUndefined, select_autoescape

from tests.integration.roles import PROJECT_ROOT
from utils.cache.files import read_text
from utils.roles.entity.name import entity_name

ROLE = "web-app-bigbluebutton"
ENV_TEMPLATE = PROJECT_ROOT / "roles" / ROLE / "templates/test.env.j2"
SCRIPT = PROJECT_ROOT / "roles" / ROLE / "tests/e2e/cli/test.sh"
AKKA = "bigbluebutton-apps-akka-1"
BUS = "bigbluebutton-redis-1"
AFTER_BACKUP = "2026-12-22T11:39:09.178152582Z"
CONTAINER = """#!/bin/sh
[ "$1 $2 $3 $4 $5" = 'inspect --type container --format {{.State.StartedAt}}' ] || exit 64
cat "$STARTED_AT/$6"
"""


def run_cli_test(
    started_at: dict[str, str], *, stack_host: bool
) -> subprocess.CompletedProcess[str]:
    """
    Args:
        started_at: per existing container, the start time the engine reports.
        stack_host: whether the node runs the compose project.

    Returns:
        The finished role test, run with the rendered ``test.env``.
    """
    jinja = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    jinja.filters["bool"] = bool
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        for name, moment in started_at.items():
            (work / name).write_text(moment)
        stub = work / "container"
        stub.write_text(CONTAINER)
        stub.chmod(0o700)
        env_file = work / "test.env"
        env_file.write_text(
            jinja.from_string(read_text(str(ENV_TEMPLATE))).render(
                entity_name=entity_name(ROLE), IS_STACK_HOST=stack_host
            )
        )
        return subprocess.run(
            [
                "bash",
                "-c",
                'set -ea; . "$1"; set +ea; bash "$2"',
                "run_one",
                str(env_file),
                str(SCRIPT),
            ],
            env={
                **os.environ,
                "PATH": f"{work}{os.pathsep}{os.environ['PATH']}",
                "STARTED_AT": str(work),
            },
            capture_output=True,
            text=True,
            check=False,
        )


class TestBusStartOrder(unittest.TestCase):
    def test_a_bus_that_restarted_behind_akka_fails(self) -> None:
        result = run_cli_test(
            {AKKA: AFTER_BACKUP, BUS: "2026-12-22T11:39:36.470137787Z"},
            stack_host=True,
        )

        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIn(f"FAIL: {BUS}", result.stdout)

    def test_starts_within_one_second_are_told_apart(self) -> None:
        for bus_started, returncode in (
            ("2026-12-22T11:39:09.470137787Z", 1),
            ("2026-12-22T11:39:09.09Z", 0),
        ):
            with self.subTest(bus_started=bus_started):
                result = run_cli_test(
                    {AKKA: AFTER_BACKUP, BUS: bus_started}, stack_host=True
                )

                self.assertEqual(
                    result.returncode, returncode, result.stdout + result.stderr
                )

    def test_a_bus_that_ran_through_the_backup_passes(self) -> None:
        result = run_cli_test(
            {AKKA: AFTER_BACKUP, BUS: "2026-12-22T10:39:22.9Z"}, stack_host=True
        )

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_missing_container_is_no_pass(self) -> None:
        for present in (AKKA, BUS):
            with self.subTest(present=present):
                result = run_cli_test({present: AFTER_BACKUP}, stack_host=True)

                self.assertNotEqual(result.returncode, 0, result.stdout)

    def test_a_node_without_the_stack_is_skipped(self) -> None:
        result = run_cli_test({}, stack_host=False)

        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
