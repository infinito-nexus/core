# covers: roles/web-app-stalwart/** roles/sys-svc-compose/files/python/swarm/registry_sync.py roles/sys-svc-compose/tests/integration/python/files/fixtures/_registry_docker.py
from __future__ import annotations

import json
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
COMPOSE_ROLE = PROJECT_ROOT / "roles" / "sys-svc-compose"
REGISTRY_SYNC = COMPOSE_ROLE / "files/python/swarm/registry_sync.py"
REGISTRY_DOCKER = (
    COMPOSE_ROLE / "tests/integration/python/files/fixtures/_registry_docker.py"
)
REGISTRY = "manager.example:5000"
LAST_SERIES = "stalwartlabs/stalwart:v0.16"
SERVICE = "stalwart_stalwart"
X86 = {"Architecture": "x86_64", "OS": "linux"}
ARM = {"Architecture": "aarch64", "OS": "linux"}
EVERY_PLATFORM = {
    "manifests": [
        {
            "digest": f"sha256:{architecture}",
            "platform": {"os": "linux", "architecture": architecture},
        }
        for architecture in ("amd64", "arm64")
    ]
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

UPGRADE_STUB = r"""#!/bin/sh
printf '%s\n' "$*" >>"$STUB_CALLS"
case "$*" in
  *" --help") echo "stalwart-migrate migrates a Stalwart v0.16 deployment to v1.0" ;;
  *"{{.Config.Image}}"*) cat "$STUB_RUNNING" ;;
  *"{{.Image}}"*) if grep -q ':v0.16@' "$STUB_RUNNING"; then echo sha256:amd64; else echo sha256:old; fi ;;
  *"{{if .State.Health}}"*) echo healthy ;;
  "pull -q "*) docker pull "$3" ;;
  "image inspect "*) docker "$@" ;;
  "service update --image "*) echo "$4@sha256:index" >"$STUB_RUNNING" ;;
esac
"""
COMPOSE_STUB = r"""#!/bin/sh
sed -n 's/^    image: "\(.*\)"$/\1@pulled/p' "$4" >"$STUB_RUNNING"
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
            "TARGET_VERSION": TARGET_VERSION,
            "NETWORK": "stalwart_net",
            "PG_ADMIN": "postgres",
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
            "SOURCE_REPOSITORY": "stalwartlabs/stalwart",
            "REGISTRY_PREFIX": "",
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


class TestTheUpgradeTakesTheImageFromThePublicRegistry(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        for name, text in (("container", UPGRADE_STUB), ("compose", COMPOSE_STUB)):
            (bin_dir / name).write_text(text)
            (bin_dir / name).chmod(0o755)
        (bin_dir / "docker").symlink_to(REGISTRY_DOCKER)
        self.running = self.root / "running"
        self.state = {
            "nodes": {"manager": X86, "worker": ARM},
            "requests": [],
            "registries": {LAST_SERIES: EVERY_PLATFORM},
            "local": {},
            "route": {"mirrors": None, "http": "", "https": "", "no": ""},
            "upstream_away": False,
            "failing": "",
            "referrers": False,
        }

    def run_phase(self, phase: str, mode: str) -> subprocess.CompletedProcess[str]:
        """Run one phase with the files the deploy stages in that mode.

        Args:
            phase: the argument of the script.
            mode: ``compose`` or ``swarm``.

        Returns:
            The finished script; ``self.state`` and ``self.calls`` hold the
            registries and the container CLI calls after it.
        """
        stage = self.root / "migrate-v016"
        stage.mkdir(exist_ok=True)
        shutil.copy(SCRIPT, stage / "migrate.sh")
        values = {
            "IMAGE": "stalwartlabs/stalwart-migrate:1.0.4",
            "TARGET_VERSION": "v1.0.1",
            "DEPLOYMENT_MODE": mode,
            "SOURCE_REPOSITORY": "stalwartlabs/stalwart",
            "REGISTRY_PREFIX": "",
            "STACK_DIR": str(self.root),
            "COMPOSE_SERVICE": "stalwart",
            "STALWART_ADDRESS": "stalwart",
        }
        if mode == "swarm":
            shutil.copy(REGISTRY_SYNC, stage / "registry_sync.py")
            values |= {
                "REGISTRY_PREFIX": f"{REGISTRY}/",
                "STALWART_SERVICE": SERVICE,
            }
        (stage / "migrate.env").write_text(
            "".join(f"{key}={shlex.quote(value)}\n" for key, value in values.items())
        )
        state, calls = self.root / "state.json", self.root / "container.log"
        state.write_text(json.dumps(self.state))
        calls.write_text("")
        done = subprocess.run(
            ["bash", str(stage / "migrate.sh"), phase],
            env={
                "PATH": f"{self.root / 'bin'}{os.pathsep}{os.environ['PATH']}",
                "STUB_CALLS": str(calls),
                "STUB_RUNNING": str(self.running),
                "STUB_STATE": str(state),
                "STUB_LOG": str(self.root / "docker.log"),
                "STUB_REGISTRY": REGISTRY,
            },
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            check=False,
        )
        self.state = json.loads(state.read_text())  # nocheck: cache-read  stub state
        self.calls = calls.read_text().splitlines()  # nocheck: cache-read  stub log
        return done

    def updates(self) -> list[str]:
        return [call for call in self.calls if call.startswith("service update ")]

    def test_a_swarm_service_moves_to_an_image_every_node_can_pull(self) -> None:
        self.running.write_text(f"{REGISTRY}/stalwartlabs/stalwart:v0.16.5\n")
        done = self.run_phase("upgrade", "swarm")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        mirrored = f"{REGISTRY}/{LAST_SERIES}"
        self.assertEqual(
            self.updates(), [f"service update --image {mirrored} {SERVICE}"]
        )
        self.assertEqual(self.state["registries"][mirrored], EVERY_PLATFORM)

    def test_a_second_run_accepts_the_digest_swarm_pinned(self) -> None:
        for worker in (X86, ARM):
            with self.subTest(worker=worker):
                self.state["nodes"]["worker"] = worker
                self.running.write_text(f"{REGISTRY}/stalwartlabs/stalwart:v0.16.5\n")
                first = self.run_phase("upgrade", "swarm")
                self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
                self.assertEqual(len(self.updates()), 1)
                second = self.run_phase("upgrade", "swarm")
                self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
                self.assertIn("already is the last v0.16 release", second.stdout)
                self.assertEqual(self.updates(), [])

    def test_a_missing_upstream_stops_before_the_service_changes(self) -> None:
        self.running.write_text(f"{REGISTRY}/stalwartlabs/stalwart:v0.16.5\n")
        self.state["upstream_away"] = True
        done = self.run_phase("upgrade", "swarm")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(f"cannot be mirrored from {LAST_SERIES}", done.stderr)
        self.assertEqual(self.updates(), [])

    def test_a_moved_series_tag_is_mirrored_again(self) -> None:
        mirrored = f"{REGISTRY}/{LAST_SERIES}"
        self.running.write_text(f"{REGISTRY}/stalwartlabs/stalwart:v0.16.5\n")
        older = [
            entry | {"digest": f"{entry['digest']}-older"}
            for entry in EVERY_PLATFORM["manifests"]
        ]
        self.state["registries"][mirrored] = {"manifests": older}
        done = self.run_phase("upgrade", "swarm")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(self.state["registries"][mirrored], EVERY_PLATFORM)

    def test_a_stale_local_copy_does_not_hide_a_failed_pull(self) -> None:
        self.running.write_text(f"{LAST_SERIES}@old\n")
        self.state["local"][LAST_SERIES] = {"digest": "sha256:amd64"}
        self.state["upstream_away"] = True
        done = self.run_phase("upgrade", "compose")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn(f"{LAST_SERIES} cannot be pulled", done.stderr)

    def test_compose_runs_the_public_image(self) -> None:
        self.running.write_text("stalwartlabs/stalwart:v0.16.5\n")
        done = self.run_phase("upgrade", "compose")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        running = self.running.read_text()  # nocheck: cache-read  stub state
        self.assertEqual(running, f"{LAST_SERIES}@pulled\n")
        self.assertEqual(list(self.state["registries"]), [LAST_SERIES])

    def test_both_modes_require_the_same_public_image(self) -> None:
        for mode, prefix in (("compose", ""), ("swarm", f"{REGISTRY}/")):
            with self.subTest(mode=mode):
                self.running.write_text(f"{prefix}stalwartlabs/stalwart:v0.16.5\n")
                done = self.run_phase("check", mode)
                self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
                self.assertIn(f"not the last v0.16 release {LAST_SERIES};", done.stderr)


if __name__ == "__main__":
    unittest.main()
