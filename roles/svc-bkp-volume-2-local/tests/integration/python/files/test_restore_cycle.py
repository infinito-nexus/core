from __future__ import annotations

import os
import subprocess
import tempfile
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
    ("container", CONTAINER_STUB),
)
HEALTHY = {"STUB_HEALTH": "healthy", "STUB_RESTARTS": "0", "STUB_DIE_EXITS": ""}


def _drill(
    code_derived: str | None, registry: str, restored: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """
    Args:
        code_derived: the value of BKP_TEST_VOLUMES_CODE_DERIVED, or None to
            leave it unset.
        registry: LOCAL when the scratch image is already on the host,
            REACHABLE when it must be pulled, DOWN when every pull fails,
            RECOVERING when the first OUTAGE_PULLS pulls fail.
        restored: the health, the restart count and the exit codes the
            container stub reports for every restored container.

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
                **restored,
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
        result = _drill(code_derived, LOCAL, HEALTHY)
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
        result = _drill(None, LOCAL, HEALTHY)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(_emptied(result), [])
        self.assertNotIn("Stopping every subject", result.stdout)


class TestScratchImage(unittest.TestCase):
    def test_a_local_image_is_not_pulled(self) -> None:
        result = _drill(DOCS, LOCAL, HEALTHY)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.count("STUB-PULLED"), 0)

    def test_a_missing_image_is_pulled_before_the_teardown(self) -> None:
        result = _drill(DOCS, REACHABLE, HEALTHY)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.count("STUB-PULLED"), 1)
        self.assertLess(
            result.stdout.index("OK: scratch image scratch:stub is local"),
            result.stdout.index("Stopping every subject"),
        )

    def test_an_unpullable_image_fails_before_the_teardown(self) -> None:
        result = _drill(DOCS, DOWN, HEALTHY)
        self.assertNotEqual(result.returncode, 0, result.stdout)
        self.assertEqual(result.stderr.count("STUB-PULLED"), len(_slept(result)) + 1)
        self.assertIn("nothing was torn down", result.stdout)
        self.assertNotIn("Stopping every subject", result.stdout)
        self.assertEqual(_emptied(result), [])

    def test_the_pull_outlasts_a_registry_outage_of_minutes(self) -> None:
        result = _drill(DOCS, DOWN, HEALTHY)
        self.assertGreaterEqual(sum(_slept(result)), REGISTRY_OUTAGE_S)

    def test_a_registry_back_within_the_backoff_does_not_fail_the_drill(
        self,
    ) -> None:
        result = _drill(DOCS, RECOVERING, HEALTHY)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(result.stderr.count("STUB-PULLED"), OUTAGE_PULLS + 1)
        self.assertLess(
            result.stdout.index("OK: scratch image scratch:stub is local"),
            result.stdout.index("Stopping every subject"),
        )


class TestStabilityWithoutHealthcheck(unittest.TestCase):
    def _restored(self, restarts: str, exits: str) -> subprocess.CompletedProcess[str]:
        return _drill(
            DOCS,
            LOCAL,
            {
                "STUB_HEALTH": "none",
                "STUB_RESTARTS": restarts,
                "STUB_DIE_EXITS": exits,
            },
        )

    def test_a_container_that_never_restarts_is_stable(self) -> None:
        result = self._restored("0", "")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertNotIn("was started again", result.stdout)

    def test_one_restart_after_exit_0_is_a_finished_run(self) -> None:
        result = self._restored("1", "0")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn(
            "OK: app finished with exit 0 and was started again", result.stdout
        )

    def test_any_other_restart_is_a_crash_loop(self) -> None:
        for restarts, exits in (("1", "1"), ("1", "0,137"), ("1", ""), ("2", "0,0")):
            with self.subTest(restarts=restarts, exits=exits):
                result = self._restored(restarts, exits)
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn(
                    f"FAIL: app is crash-looping (status running, restarts 0 -> {restarts})",
                    result.stdout,
                )


if __name__ == "__main__":
    unittest.main()
