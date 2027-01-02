from __future__ import annotations

import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from . import PROJECT_ROOT

ROLE = PROJECT_ROOT / "roles" / "svc-bkp-volume-2-local"
SCRIPT = ROLE / "tests" / "e2e" / "cli" / "restore_cycle.sh"
ENV_KEY = "BKP_TEST_VOLUMES_CODE_DERIVED"
APP = "app_data"
DOCS = "docs_docs_sites"
LOKI = "loki_data"
CONTAINERS = f"app|app|{APP},docs|docs|{DOCS},loki|loki|{LOKI}"
EMPTIED = "STUB-EMPTIED "
FIXTURES = Path(__file__).parent / "fixtures"
CONTAINER_STUB = FIXTURES / "restore_cycle" / "container.sh"
COMPOSE_STUB = FIXTURES / "restore_cycle" / "compose.sh"
SLEEP_STUB = FIXTURES / "restore_cycle" / "sleep.sh"
DATE_STUB = FIXTURES / "restore_cycle" / "date.sh"
LOCAL, REACHABLE, DOWN, RECOVERING = "local", "reachable", "down", "recovering"
OUTAGE_PULLS = 4
REGISTRY_OUTAGE_S = 300
REGISTRY = {
    LOCAL: {"STUB_IMAGE_MISSING": "", "STUB_PULL_FAILS": ""},
    REACHABLE: {"STUB_IMAGE_MISSING": "1", "STUB_PULL_FAILS": ""},
    DOWN: {"STUB_IMAGE_MISSING": "1", "STUB_PULL_FAILS": "1"},
    RECOVERING: {
        "STUB_IMAGE_MISSING": "1",
        "STUB_PULL_FAILS": "",
        "STUB_PULL_FAILS_FIRST": str(OUTAGE_PULLS),
    },
}
STUBS = (
    ("compose", COMPOSE_STUB),
    ("sleep", SLEEP_STUB),
    ("date", DATE_STUB),
    ("container", CONTAINER_STUB),
)


def _drill(
    code_derived: str | None, registry: str, **stub: str
) -> subprocess.CompletedProcess[str]:
    """
    Args:
        code_derived: the value of BKP_TEST_VOLUMES_CODE_DERIVED, or None to
            leave it unset.
        registry: LOCAL when the scratch image is already on the host,
            REACHABLE when it must be pulled, DOWN when every pull fails,
            RECOVERING when the first OUTAGE_PULLS pulls fail.
        stub: further settings of the container stub.

    Returns:
        The finished drill.
    """
    with tempfile.TemporaryDirectory() as scratch:
        root = Path(scratch)
        bin_dir = root / "bin"
        bin_dir.mkdir()
        for name, fixture in STUBS:
            (bin_dir / name).symlink_to(fixture)
        checkout = root / "checkout"
        (checkout / "cli" / "administration" / "recover").mkdir(parents=True)
        workdir = root / "compose"
        workdir.mkdir()
        (root / "repo" / "gen" / APP / "files").mkdir(parents=True)
        env = {key: value for key, value in os.environ.items() if key != ENV_KEY}
        env.update(
            {
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "STUB_CONTAINERS": CONTAINERS,
                "STUB_WORKDIR": str(workdir),
                "BKP_TEST_HEALTH_TIMEOUT": "5",
                "BKP_TEST_PYTHON": "true",
                "BKP_TEST_REPO_ROOT": str(checkout),
                "BKP_TEST_SCRATCH_IMAGE": "scratch:stub",
                "BKP_TEST_WORKSPACES": "false",
                "DR_TOKEN": "dr-stub",
                "REPO_DIR": str(root / "repo"),
                "NEWEST_GENERATION": "gen",
                **REGISTRY[registry],
                **stub,
            }
        )
        if code_derived is not None:
            env[ENV_KEY] = code_derived
        return subprocess.run(
            ["bash", str(SCRIPT)],
            capture_output=True,
            text=True,
            env=env,
            check=False,
        )


def _slept(result: subprocess.CompletedProcess[str]) -> list[int]:
    return [
        int(line.removeprefix("STUB-SLEPT "))
        for line in result.stderr.splitlines()
        if line.startswith("STUB-SLEPT ")
    ]


def _emptied(result: subprocess.CompletedProcess[str]) -> list[str]:
    return sorted(
        line.removeprefix(EMPTIED)
        for line in result.stdout.splitlines()
        if line.startswith(EMPTIED)
    )


class TestCodeDerivedVolumes(unittest.TestCase):
    def _passed(self, code_derived: str) -> subprocess.CompletedProcess[str]:
        result = _drill(code_derived, LOCAL)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def test_a_code_derived_volume_is_kept(self) -> None:
        result = self._passed(DOCS)
        self.assertEqual(_emptied(result), [APP, LOKI])
        self.assertIn(
            f"OK: 1 volume(s) derived from code are kept: {DOCS};", result.stdout
        )

    def test_a_plain_backup_false_volume_is_still_emptied(self) -> None:
        result = self._passed(DOCS)
        self.assertIn(LOKI, _emptied(result))
        self.assertIn(f"must be rebuilt by their own service: {LOKI}", result.stdout)

    def test_negative_control_an_undeclared_volume_is_emptied(self) -> None:
        result = self._passed("")
        self.assertEqual(_emptied(result), [APP, DOCS, LOKI])
        self.assertNotIn("derived from code", result.stdout)

    def test_a_name_is_matched_whole_not_as_a_prefix(self) -> None:
        self.assertEqual(_emptied(self._passed("docs,sites")), [APP, DOCS, LOKI])

    def test_several_names_are_split_on_commas(self) -> None:
        self.assertEqual(_emptied(self._passed(f"{LOKI},{DOCS}")), [APP])

    def test_an_unset_list_fails_before_the_teardown(self) -> None:
        result = _drill(None, LOCAL)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(_emptied(result), [])
        self.assertNotIn("Stopping every subject", result.stdout)


class TestContainersWithoutHealthcheck(unittest.TestCase):
    ONE_OFF = "APP_RUNNER_ONE_OFF=true"

    def _restarted(
        self, times: int, last_exit: str, env: str
    ) -> subprocess.CompletedProcess[str]:
        return _drill(
            DOCS,
            LOCAL,
            STUB_CONTAINERS=f"loki|loki|{LOKI}",
            STUB_HEALTH="none",
            STUB_RESTARTS=str(times),
            STUB_LAST_EXIT=last_exit,
            STUB_ENV=env,
        )

    def test_a_container_that_stays_up_or_ends_after_its_task_passes(self) -> None:
        for times, env in ((0, ""), (0, self.ONE_OFF), (1, self.ONE_OFF)):
            with self.subTest(times=times, env=env):
                result = self._restarted(times, "0", env)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_every_other_restart_fails_the_drill(self) -> None:
        for times, last_exit, env in (
            (1, "0", ""),
            (1, "0", "APP_RUNNER_ONE_OFF=false"),
            (1, "0", "NOT_ONE_OFFS=true"),
            (1, "1", self.ONE_OFF),
            (1, "137", self.ONE_OFF),
            (1, "", self.ONE_OFF),
            (2, "0", self.ONE_OFF),
        ):
            with self.subTest(times=times, last_exit=last_exit, env=env):
                result = self._restarted(times, last_exit, env)
                self.assertNotEqual(result.returncode, 0, result.stdout)
                self.assertIn("loki is crash-looping", result.stdout)


class TestContainersThatWaitForTheirDependencies(unittest.TestCase):
    TIMEOUT_S = 400
    DEPENDENCY_READY_S = 90

    def _judged(self, timeout_s: int, **stub: str) -> subprocess.CompletedProcess[str]:
        settings = {
            "STUB_CONTAINERS": f"loki|loki|{LOKI},app|app|{APP}",
            "STUB_HEALTH": "none",
            "STUB_LATE": "app",
            "STUB_LATE_S": str(self.DEPENDENCY_READY_S),
            "STUB_PAUSE_S": "3",
            "BKP_TEST_HEALTH_TIMEOUT": str(timeout_s),
        }
        return _drill(DOCS, LOCAL, **{**settings, **stub})

    def _assert_crash_looping(self, result: subprocess.CompletedProcess[str]) -> None:
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertIn("loki is crash-looping", result.stdout)

    def test_a_container_that_settles_within_the_timeout_passes(self) -> None:
        for dies_at in ("2 6 14", "1 3 7 15 31 63 104"):
            with self.subTest(dies_at=dies_at):
                result = self._judged(self.TIMEOUT_S, STUB_DIES_AT=dies_at)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertLess(sum(_slept(result)), self.TIMEOUT_S)

    def test_containers_that_settle_side_by_side_pass(self) -> None:
        names = [f"loki{number}" for number in range(5)]
        result = self._judged(
            self.TIMEOUT_S,
            STUB_CONTAINERS=",".join(f"{name}|{name}|{LOKI}" for name in names),
            STUB_DIES_AT="1 3 7 15 31 63 104",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in names:
            self.assertIn(f"OK: {name} settled after 7 restart(s)", result.stdout)

    def test_exits_during_the_start_of_the_projects_count(self) -> None:
        result = self._judged(110, STUB_UP_UNTIL="100", STUB_DIES_AT="10 40 102")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("longest run before 59s", result.stdout)

    def test_a_container_that_settled_while_others_started_passes(self) -> None:
        result = self._judged(self.TIMEOUT_S, STUB_LATE_S="395", STUB_DIES_AT="5")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_one_restart_late_in_a_long_start_passes_soon(self) -> None:
        result = self._judged(self.TIMEOUT_S, STUB_UP_UNTIL="600", STUB_DIES_AT="578")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertLess(sum(_slept(result)), self.DEPENDENCY_READY_S)

    def test_a_container_that_comes_up_just_before_the_timeout_passes(self) -> None:
        result = self._judged(
            self.TIMEOUT_S,
            STUB_CONTAINERS=f"app|app|{APP},loki|loki|{LOKI}",
            STUB_LATE_S=str(self.TIMEOUT_S - 5),
            STUB_DIES_AT_LOKI=f"200 {self.TIMEOUT_S - 10}",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_runner_may_do_several_tasks_while_another_container_settles(
        self,
    ) -> None:
        result = self._judged(
            self.TIMEOUT_S,
            STUB_CONTAINERS=f"loki|loki|{LOKI},other|other|{DOCS}",
            STUB_ENV=TestContainersWithoutHealthcheck.ONE_OFF,
            STUB_DIES_AT_LOKI=" ".join(map(str, range(60, 2 * self.TIMEOUT_S, 60))),
            STUB_ENDS_WITH_LOKI="0",
            STUB_DIES_AT_OTHER="2 50 110",
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_loop_whose_first_crash_came_early_fails(self) -> None:
        dies_at = [2, *range(64, 2 * self.TIMEOUT_S, 62)]
        self._assert_crash_looping(
            self._judged(self.TIMEOUT_S, STUB_DIES_AT=" ".join(map(str, dies_at)))
        )

    def test_a_loop_that_has_no_crash_between_two_looks_fails(self) -> None:
        dies_at = range(20, 3 * self.TIMEOUT_S, 20)
        for up_until in ("602", "604"):
            with self.subTest(up_until=up_until):
                self._assert_crash_looping(
                    self._judged(
                        self.TIMEOUT_S,
                        STUB_UP_UNTIL=up_until,
                        STUB_DIES_AT=" ".join(map(str, dies_at)),
                    )
                )

    def test_a_loop_beside_a_container_that_settles_fails(self) -> None:
        dies_at = range(100, 2 * self.TIMEOUT_S, 100)
        self._assert_crash_looping(
            self._judged(
                self.TIMEOUT_S,
                STUB_CONTAINERS=f"loki|loki|{LOKI},other|other|{DOCS}",
                STUB_DIES_AT_LOKI=" ".join(map(str, dies_at)),
                STUB_DIES_AT_OTHER="2 50",
            )
        )

    def test_the_open_event_stream_does_not_hold_the_output_of_the_drill(self) -> None:
        stays_s = 60
        begun = time.monotonic()
        result = self._judged(self.TIMEOUT_S, STUB_EVENTS_STAY_S=str(stays_s))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertLess(time.monotonic() - begun, stays_s)

    def test_a_container_that_settles_too_late_fails(self) -> None:
        self._assert_crash_looping(self._judged(110, STUB_DIES_AT="2 6 14 102"))

    def test_a_loop_slower_than_the_check_window_fails(self) -> None:
        for period_s in (20, 40, 100):
            with self.subTest(period_s=period_s):
                dies_at = range(period_s, 2 * self.TIMEOUT_S, period_s)
                self._assert_crash_looping(
                    self._judged(
                        self.TIMEOUT_S, STUB_DIES_AT=" ".join(map(str, dies_at))
                    )
                )

    def test_a_container_nothing_will_restart_fails_at_once(self) -> None:
        for state in ("exited 1", "dead 0"):
            with self.subTest(state=state):
                result = self._judged(
                    self.TIMEOUT_S, STUB_STATE=state, STUB_RESTARTS="0"
                )
                self._assert_crash_looping(result)
                self.assertLess(sum(_slept(result)), 2 * self.DEPENDENCY_READY_S)


class TestScratchImage(unittest.TestCase):
    def test_a_local_image_is_not_pulled(self) -> None:
        result = _drill(DOCS, LOCAL)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.count("STUB-PULLED"), 0)

    def test_a_missing_image_is_pulled_before_the_teardown(self) -> None:
        result = _drill(DOCS, REACHABLE)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.count("STUB-PULLED"), 1)
        self.assertLess(
            result.stdout.index("OK: scratch image scratch:stub is local"),
            result.stdout.index("Stopping every subject"),
        )

    def test_an_unpullable_image_fails_before_the_teardown(self) -> None:
        result = _drill(DOCS, DOWN)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stderr.count("STUB-PULLED"), len(_slept(result)) + 1)
        self.assertIn("nothing was torn down", result.stdout)
        self.assertNotIn("Stopping every subject", result.stdout)
        self.assertEqual(_emptied(result), [])

    def test_the_pull_outlasts_a_registry_outage_of_minutes(self) -> None:
        result = _drill(DOCS, DOWN)
        self.assertGreaterEqual(sum(_slept(result)), REGISTRY_OUTAGE_S)

    def test_a_registry_back_within_the_backoff_does_not_fail_the_drill(
        self,
    ) -> None:
        result = _drill(DOCS, RECOVERING)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.count("STUB-PULLED"), OUTAGE_PULLS + 1)
        self.assertLess(
            result.stdout.index("OK: scratch image scratch:stub is local"),
            result.stdout.index("Stopping every subject"),
        )


if __name__ == "__main__":
    unittest.main()
