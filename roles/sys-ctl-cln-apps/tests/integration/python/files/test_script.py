from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles" / "sys-ctl-cln-apps" / "files" / "shell" / "script.sh"

FIXTURES = Path(__file__).parent / "fixtures"
FAKE_CONTAINER = FIXTURES / "container.sh"
FAKE_RESOLVER = FIXTURES / "resolver.sh"
GARBAGE_COLLECTOR_SCRIPT = FIXTURES / "garbage_collector.sh"


class DispatcherCase:
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        root = Path(self._tmp.name)
        self.bin = root / "bin"
        self.manifest = root / "garbage-collector"
        self.markers = root / "markers"
        for directory in (self.bin, self.manifest, self.markers):
            directory.mkdir()
        (self.bin / "container").symlink_to(FAKE_CONTAINER)
        (self.bin / "resolver").symlink_to(FAKE_RESOLVER)

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def app(
        self,
        name: str,
        *,
        container: str,
        mode: str = "compose",
        exit_code: int = 0,
        sleep: int = 0,
        stack: str | None = None,
    ) -> None:
        entry = self.manifest / name
        entry.mkdir()
        shutil.copy(GARBAGE_COLLECTOR_SCRIPT, entry / "garbage_collector.sh")
        stack = name if stack is None else stack
        (entry / "garbage_collector.env").write_text(
            f"DEPLOYMENT_MODE={mode}\nGARBAGE_COLLECTOR_CONTAINER={container}\nGARBAGE_COLLECTOR_STACK={stack}\nGARBAGE_COLLECTOR_SERVICE_KEY={container}\nSTUB_EXIT={exit_code}\nSTUB_SLEEP={sleep}\n",
        )

    def marker(self, name: str) -> str | None:
        path = self.markers / name
        if not path.is_file():
            return None
        return path.read_text().strip()  # nocheck: cache-read  written by the run

    def run_dispatcher(
        self, mode: str, timeout: str = "30"
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            ["/bin/bash", str(SCRIPT), mode],
            env={
                "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
                "GARBAGE_COLLECTOR_MANIFEST_DIR": str(self.manifest),
                "GARBAGE_COLLECTOR_APP_TIMEOUT": timeout,
                "BIN_RESOLVE_CONTAINER_ID": str(self.bin / "resolver"),
                "FAKE_RUNNING": "pass-c fail-c",
                "MARKER_DIR": str(self.markers),
            },
            capture_output=True,
            text=True,
            check=False,
        )


class TestDispatcher(DispatcherCase, unittest.TestCase):
    def setUp(self) -> None:
        super().setUp()
        self.app("a-pass", container="pass-c")
        self.app("b-fail", container="fail-c", exit_code=3)
        self.app("c-skip", container="skip-c")

    def test_a_failing_app_does_not_stop_the_ones_after_it(self) -> None:
        self.app("d-after", container="pass-c")
        self.run_dispatcher("routine")
        self.assertEqual(self.marker("d-after"), "routine pass-c")

    def test_the_failing_app_is_named(self) -> None:
        done = self.run_dispatcher("routine")
        self.assertIn("garbage collector failed for: b-fail", done.stderr)

    def test_one_failure_fails_the_run(self) -> None:
        self.assertEqual(self.run_dispatcher("routine").returncode, 1)

    def test_an_app_without_a_running_container_is_skipped_with_a_warning(
        self,
    ) -> None:
        done = self.run_dispatcher("routine")
        self.assertIsNone(self.marker("c-skip"))
        self.assertIn("c-skip: warning: skipped", done.stdout)

    def test_the_mode_reaches_every_script(self) -> None:
        self.run_dispatcher("pressure")
        self.assertEqual(self.marker("a-pass"), "pressure pass-c")
        self.assertEqual(self.marker("b-fail"), "pressure fail-c")

    def test_passing_and_skipped_apps_exit_zero(self) -> None:
        for leftover in (self.manifest / "b-fail").iterdir():
            leftover.unlink()
        (self.manifest / "b-fail").rmdir()
        done = self.run_dispatcher("routine")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_an_unknown_mode_runs_nothing(self) -> None:
        done = self.run_dispatcher("now")
        self.assertEqual(done.returncode, 64)
        self.assertEqual(list(self.markers.iterdir()), [])


class TestDispatcherSwarm(DispatcherCase, unittest.TestCase):
    def test_a_task_on_another_node_is_skipped(self) -> None:
        self.app("swarm-app", container="remote", mode="swarm")
        done = self.run_dispatcher("routine")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIsNone(self.marker("swarm-app"))

    def test_a_local_task_gets_the_resolved_container_id(self) -> None:
        self.app("swarm-app", container="local", mode="swarm")
        self.run_dispatcher("routine")
        self.assertEqual(self.marker("swarm-app"), "routine cid-swarm-app")

    def test_a_broken_resolver_fails_the_app(self) -> None:
        self.app("swarm-app", container="broken", mode="swarm")
        done = self.run_dispatcher("routine")
        self.assertEqual(done.returncode, 1)
        self.assertIn("garbage collector failed for: swarm-app", done.stderr)

    def test_a_worker_without_a_local_task_is_skipped_quietly(self) -> None:
        self.app("swarm-app", container="worker", mode="swarm")
        done = self.run_dispatcher("routine")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("swarm-app: skipped", done.stdout)
        self.assertNotIn("warning", done.stdout + done.stderr)

    def test_a_service_without_a_running_task_is_skipped_with_a_warning(self) -> None:
        self.app("swarm-app", container="down", mode="swarm")
        done = self.run_dispatcher("routine")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIsNone(self.marker("swarm-app"))
        self.assertIn("swarm-app: warning: skipped", done.stdout)

    def test_an_empty_stack_fails_the_app_by_name(self) -> None:
        self.app("swarm-app", container="local", mode="swarm", stack="")
        done = self.run_dispatcher("routine")
        self.assertEqual(done.returncode, 1)
        self.assertIsNone(self.marker("swarm-app"))
        self.assertIn(
            "garbage_collector.env of swarm-app leaves GARBAGE_COLLECTOR_STACK empty",
            done.stdout,
        )
        self.assertIn("garbage collector failed for: swarm-app", done.stderr)


class TestDispatcherTimeout(DispatcherCase, unittest.TestCase):
    def test_a_hanging_app_is_cut_off_and_named(self) -> None:
        self.app("hang", container="pass-c", sleep=30)
        done = self.run_dispatcher("routine", timeout="1")
        self.assertEqual(done.returncode, 1)
        self.assertIn("garbage collector failed for: hang", done.stderr)

    def test_the_budget_reaches_every_script(self) -> None:
        self.app("a-pass", container="pass-c")
        self.run_dispatcher("routine", timeout="17")
        self.assertEqual(self.marker("a-pass.timeout"), "17")

    def test_a_budget_that_is_no_number_of_seconds_runs_nothing(self) -> None:
        self.app("a-pass", container="pass-c")
        for timeout in ("0", "1h", ""):
            with self.subTest(timeout=timeout):
                done = self.run_dispatcher("routine", timeout=timeout)
                self.assertNotEqual(done.returncode, 0)
                self.assertIsNone(self.marker("a-pass"))


class TestDispatcherHost(DispatcherCase, unittest.TestCase):
    def test_a_host_without_a_manifest_directory_has_nothing_to_collect(self) -> None:
        self.manifest.rmdir()
        done = self.run_dispatcher("routine")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_an_engine_that_does_not_answer_fails_the_app_instead_of_skipping_it(
        self,
    ) -> None:
        self.app("a-pass", container="pass-c")
        (self.bin / "container").unlink()
        (self.bin / "container").symlink_to(shutil.which("false"))
        done = self.run_dispatcher("routine")
        self.assertIn("garbage collector failed for: a-pass", done.stderr)
        self.assertEqual(done.returncode, 1)

    def test_an_app_with_an_unknown_deployment_mode_fails_by_name(self) -> None:
        self.app("a-pass", container="pass-c", mode="podman")
        done = self.run_dispatcher("routine")
        self.assertIsNone(self.marker("a-pass"))
        self.assertIn("garbage collector failed for: a-pass", done.stderr)
        self.assertEqual(done.returncode, 1)

    def test_a_run_holds_a_lock_against_a_second_one_while_a_collector_works(
        self,
    ) -> None:
        self.app("a-pass", container="pass-c")
        shutil.copy(
            FIXTURES / "lock_probe.sh", self.manifest / "a-pass/garbage_collector.sh"
        )
        done = self.run_dispatcher("routine")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIsNotNone(
            self.marker("locked"), "a second run could collect at the same time"
        )


if __name__ == "__main__":
    unittest.main()
