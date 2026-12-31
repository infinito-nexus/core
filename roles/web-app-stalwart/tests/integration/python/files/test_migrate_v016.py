from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from . import PROJECT_ROOT

ROLE_FILES = PROJECT_ROOT / "roles" / "web-app-stalwart" / "files"
SCRIPT = ROLE_FILES / "shell" / "migrate_v016.sh"
ROLE_TEST = ROLE_FILES.parent / "tests" / "e2e" / "cli" / "verify" / "tool.sh"
IMAGE = "stalwartlabs/stalwart-migrate:1.2.0"
SOURCE_IMAGE = "mirror.example/stalwartlabs/stalwart:v0.16"
TARGET_VERSION = "v1.3.2"
BANNER = "Migrate a Stalwart v0.15 or v0.16 deployment to v1"
HELP_BELOW_THE_BANNER = """
Usage: stalwart-migrate [OPTIONS] <COMMAND>

Commands:
  prepare   Review the source settings interactively and record the answers
  run       Copy v0.15 or v0.16 into v1; incremental, resumable, and final with --final
  verify    Compare the source and v1 stores
  status    Show the progress of the migration
  report    List dropped, changed and failed items and verification results
  rollback  Copy a v1 store into a new, empty v0.16 store
"""
UNFIT_BANNERS = {
    "Migrate a Stalwart v0.17 deployment to v1": "offers no migration of a Stalwart v0.16",
    "Upgrade a mail server to Stalwart v1": "offers no migration of a Stalwart v0.16",
    "Migrate a Stalwart v0.16 or v1 deployment to v2": "writes v2 stores",
}
CONTAINER_STUB = r"""#!/bin/sh
printf '%s\n' "$*" >>"$STUB_LOG"
case "$*" in
  *" --help") printf '%s\n' "$STUB_HELP" ;;
  *"{{.Config.Image}}"*) echo "stalwartlabs/stalwart:v0.16.27" ;;
  *"{{.Image}}"*) echo "sha256:last" ;;
  "image inspect "*) echo "sha256:last" ;;
  *"{{range "*) echo "stalwart_net " ;;
  *"FROM pg_database"*) echo 0 ;;
  *'RENAME TO "stalwart"'*) : >"$STUB_SWAPPED" ;;
  *"SELECT layout"*) if [ -e "$STUB_SWAPPED" ]; then echo bytea; else echo bigint; fi ;;
  *" run --final "*) exit "$STUB_FINAL_RC" ;;
  *" report "*) if [ "$STUB_REPORT_RC" != 0 ]; then exit "$STUB_REPORT_RC"; fi; echo "row of $*" ;;
esac
"""


def run_stubbed(
    root: Path, argv: list[str], banner: str, env: dict[str, str]
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run a script against a stubbed container CLI.

    Args:
        root: the empty scratch directory of this run, also its TMPDIR.
        argv: the script and its arguments.
        banner: first line of `stalwart-migrate --help`.
        env: what the script and the stub read besides that.

    Returns:
        The finished script and the container CLI calls it made, in order.
    """
    bin_dir = root / "bin"
    bin_dir.mkdir()
    stub = bin_dir / "container"
    stub.write_text(CONTAINER_STUB)
    stub.chmod(0o755)
    log = root / "container.log"
    log.touch()
    done = subprocess.run(
        ["bash", *argv],
        env={
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "TMPDIR": str(root),
            "STUB_LOG": str(log),
            "STUB_HELP": f"{banner}\n{HELP_BELOW_THE_BANNER}",
            **env,
        },
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        check=False,
    )
    calls = log.read_text().splitlines()  # nocheck: cache-read  stub call log
    return done, calls


def run_phase(
    phase: str, banner: str, final_rc: int, report_rc: int
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run one phase of the migration script as a deploy stages it.

    Args:
        phase: the argument of the script.
        banner: first line of `stalwart-migrate --help`.
        final_rc: exit code of `stalwart-migrate run --final`.
        report_rc: exit code of `stalwart-migrate report`.

    Returns:
        The finished script and the container CLI calls it made, in order.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        stage = root / "migrate-v016"
        stage.mkdir()
        script = stage / "migrate.sh"
        shutil.copy(SCRIPT, script)
        values = {
            "IMAGE": IMAGE,
            "SOURCE_IMAGE": SOURCE_IMAGE,
            "TARGET_VERSION": TARGET_VERSION,
            "NETWORK": "stalwart_net",
            "PG_ADMIN": "postgres",
            "PG_OS_USER": "engine-user",
            "PG_ADDRESS": "postgres",
            "DB": "stalwart",
            "DB_OWNER": "stalwart",
            "DB_V1": "stalwart_v1",
            "DB_V016": "stalwart_v016",
            "LAYOUT_SQL": "SELECT layout",
            "SOURCE_DIR": str(root / "etc"),
            "TARGET_DIR": str(stage / "target"),
            "STATE_DIR": str(stage / "state"),
            "BACKUP_FILE": str(stage / "backup" / "stalwart-v016.dump"),
            "MARKER": str(root / "store.layout"),
            "DEPLOYMENT_MODE": "compose",
            "STALWART_CONTAINER": "stalwart",
            "STACK_DIR": str(root),
            "COMPOSE_SERVICE": "stalwart",
            "STALWART_ADDRESS": "stalwart",
        }
        (stage / "migrate.env").write_text(
            "".join(f"{key}={shlex.quote(value)}\n" for key, value in values.items())
        )
        return run_stubbed(
            root,
            [str(script), phase],
            banner,
            {
                "STUB_SWAPPED": str(root / "swapped"),
                "STUB_FINAL_RC": str(final_rc),
                "STUB_REPORT_RC": str(report_rc),
            },
        )


def run_role_test(
    banner: str, tool_check: str
) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """Run the check of the pinned tool that CI runs on a deployed host.

    Args:
        banner: first line of `stalwart-migrate --help`.
        tool_check: `true` where Stalwart is the app under test, else `false`.

    Returns:
        The finished script and the container CLI calls it made, in order.
    """
    with tempfile.TemporaryDirectory() as tmp:
        return run_stubbed(
            Path(tmp),
            [str(ROLE_TEST)],
            banner,
            {
                "STALWART_MIGRATE_IMAGE": IMAGE,
                "STALWART_TOOL_CHECK": tool_check,
                "STALWART_VERSION": TARGET_VERSION,
                "STORE_MIGRATION_SCRIPT": str(SCRIPT),
            },
        )


def position(calls: list[str], fragment: str) -> int:
    return next(index for index, call in enumerate(calls) if fragment in call)


class TestTheDatabaseIsEnteredAsTheUserItsSocketAdmits(unittest.TestCase):
    def test_every_query_and_the_backup_run_as_that_user(self) -> None:
        for phase in ("check", "backup", "target", "final"):
            with self.subTest(phase=phase):
                done, calls = run_phase(phase, BANNER, final_rc=0, report_rc=0)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                entered = [call for call in calls if call.startswith("exec ")]
                self.assertTrue(entered)
                self.assertEqual(
                    [call for call in entered if "--user engine-user " not in call], []
                )


class TestTheUpgradePullsTheDeclaredServerImage(unittest.TestCase):
    def test_the_tag_comes_from_the_role_and_not_from_the_running_image(self) -> None:
        done, calls = run_phase("upgrade", BANNER, final_rc=0, report_rc=0)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        pulled = [call for call in calls if call.startswith("pull ")]
        self.assertEqual(pulled, [f"pull -q {SOURCE_IMAGE}"])


class TestAFailedFinalRunShowsWhyAndSwapsNothing(unittest.TestCase):
    def test_the_report_rows_follow_the_restart_of_0_16(self) -> None:
        done, calls = run_phase("final", BANNER, final_rc=1, report_rc=0)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        stop = calls.index("stop stalwart")
        final = position(calls, " run --final ")
        start = calls.index("start stalwart")
        errors = position(calls, "report --state /migrate/state --severity error")
        verify = position(calls, "report --state /migrate/state --severity verify")
        self.assertLess(stop, final)
        self.assertLess(final, start)
        self.assertLess(start, errors)
        self.assertLess(errors, verify)
        self.assertIn(" --verify-full ", calls[final])
        self.assertFalse([call for call in calls if "RENAME" in call], calls)
        self.assertIn("--severity verify", done.stderr)
        self.assertIn("the final run failed and nothing was swapped", done.stderr)

    def test_a_failing_report_still_ends_in_the_final_error(self) -> None:
        done, calls = run_phase("final", BANNER, final_rc=1, report_rc=3)
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("start stalwart", calls)
        self.assertIn("could not list the rows", done.stderr)
        self.assertIn("the final run failed and nothing was swapped", done.stderr)

    def test_a_passing_final_run_swaps_without_a_report(self) -> None:
        done, calls = run_phase("final", BANNER, final_rc=0, report_rc=0)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertFalse([call for call in calls if " report " in call], calls)
        self.assertNotIn("start stalwart", calls)
        self.assertEqual(len([call for call in calls if "RENAME" in call]), 2, calls)
        self.assertIn("final: stalwart holds the 1.x store", done.stdout)


class TestAToolThatDoesNotFitStopsTheMigrationAndTheRoleTest(unittest.TestCase):
    def test_a_deploy_leaves_the_running_server_alone(self) -> None:
        for banner, reason in UNFIT_BANNERS.items():
            with self.subTest(banner=banner):
                done, calls = run_phase("all", banner, final_rc=0, report_rc=0)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn(reason, done.stderr)
                self.assertEqual(
                    calls,
                    [
                        f"ps --quiet --filter ancestor={IMAGE}",
                        f"run --rm --user 0:0 {IMAGE} --help",
                    ],
                )

    def test_the_role_test_fails(self) -> None:
        for banner, reason in UNFIT_BANNERS.items():
            with self.subTest(banner=banner):
                done, _calls = run_role_test(banner, tool_check="true")
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn(reason, done.stderr)

    def test_the_role_test_passes_the_release_that_fits(self) -> None:
        done, calls = run_role_test(BANNER, tool_check="true")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(calls, [f"run --rm --user 0:0 {IMAGE} --help"])

    def test_the_role_test_pulls_no_tool_where_stalwart_is_a_dependency(self) -> None:
        done, calls = run_role_test(BANNER, tool_check="false")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
