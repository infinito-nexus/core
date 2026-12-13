import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

from ansible.plugins.filter.core import FilterModule as CoreFilters
from jinja2 import Environment, StrictUndefined, select_autoescape

from utils.cache.yaml import load_yaml_any

from . import PROJECT_ROOT


def _load_module(rel_path: str, name: str) -> ModuleType:
    path = PROJECT_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(name, str(path))
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


class TestComposePull(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load_module(
            "roles/sys-svc-compose/files/python/pull.py", "compose_pull_mod"
        )

    def setUp(self) -> None:
        no_systemd = patch("shutil.which", return_value=None)
        no_systemd.start()
        self.addCleanup(no_systemd.stop)

    def test_run_cmd_returns_rc_and_split_streams(self) -> None:
        cwd = Path("/")
        env = {}

        class DummyProc:
            def __init__(self, returncode: int, stdout: str, stderr: str) -> None:
                self.returncode = returncode
                self.stdout = stdout
                self.stderr = stderr

        def fake_run(*args, **kwargs):
            return DummyProc(7, "hello\n", "warn: variable is not set\n")

        with patch.object(self.m.subprocess, "run", side_effect=fake_run):
            rc, out, err = self.m.run_cmd(["echo", "x"], cwd=cwd, env=env)

        self.assertEqual(rc, 7)
        self.assertEqual(out, "hello\n")
        self.assertEqual(err, "warn: variable is not set\n")

    def test_run_cmd_reports_a_timeout_instead_of_hanging(self) -> None:
        def fake_run(*args, **kwargs):
            self.assertEqual(kwargs["timeout"], self.m.RUN_TIMEOUT_SECONDS)
            raise self.m.subprocess.TimeoutExpired(
                cmd=["compose", "build"],
                timeout=self.m.RUN_TIMEOUT_SECONDS,
                output=b"step 3/4\n",
                stderr=b"pulling\n",
            )

        with patch.object(self.m.subprocess, "run", side_effect=fake_run):
            rc, out, err = self.m.run_cmd(["compose", "build"], cwd=Path("/"), env={})

        self.assertEqual(rc, self.m.TIMEOUT_RC)
        self.assertEqual(out, "step 3/4\n")
        self.assertIn(f"timed out after {self.m.RUN_TIMEOUT_SECONDS}s", err)
        self.assertIn("pulling", err)

    def test_run_streamed_outlives_a_deadline_while_it_keeps_talking(self) -> None:
        chatty = "import time\nfor step in range(40):\n    print(step, flush=True)\n    time.sleep(0.1)\n"

        with patch.object(self.m, "RUN_SILENCE_SECONDS", 2.0):
            rc, out, _err = self.m.run_streamed(
                [sys.executable, "-I", "-S", "-c", chatty],
                cwd=Path("/"),
                env=dict(os.environ),
            )

        self.assertEqual(rc, 0)
        self.assertEqual(out.split()[-1], "39")

    def test_run_streamed_kills_a_command_that_falls_silent(self) -> None:
        with patch.object(self.m, "RUN_SILENCE_SECONDS", 0.5):
            rc, _out, err = self.m.run_streamed(
                [sys.executable, "-c", "import time; time.sleep(60)"],
                cwd=Path("/"),
                env=dict(os.environ),
            )

        self.assertEqual(rc, self.m.TIMEOUT_RC)
        self.assertIn("said nothing for 0.5s", err)

    def test_base_compose_cmd_delegates_to_wrapper(self) -> None:
        cmd = self.m.base_compose_cmd(project="p", cwd=Path("/x"))
        self.assertEqual(cmd[0], "/usr/bin/compose")
        self.assertIn("--chdir", cmd)
        self.assertIn("/x", cmd)
        self.assertIn("--project", cmd)
        self.assertIn("p", cmd)
        self.assertEqual(cmd[-1], "--")

    def test_has_buildable_services_true(self) -> None:
        config_out = """
services:
  app:
    build:
      context: .
    image: example/app
"""
        base_cmd = ["docker", "compose", "-p", "p", "-f", "a.yml"]
        with patch.object(self.m, "run_cmd", return_value=(0, config_out, "")):
            self.assertTrue(
                self.m.has_buildable_services(
                    base_cmd=base_cmd, cwd=Path("/tmp"), env={}
                )
            )

    def test_has_buildable_services_false(self) -> None:
        config_out = """
services:
  app:
    image: example/app
"""
        base_cmd = ["docker", "compose", "-p", "p", "-f", "a.yml"]
        with patch.object(self.m, "run_cmd", return_value=(0, config_out, "")):
            self.assertFalse(
                self.m.has_buildable_services(
                    base_cmd=base_cmd, cwd=Path("/tmp"), env={}
                )
            )

    def test_run_or_fail_success_does_not_raise(self) -> None:
        with patch.object(self.m, "run_cmd", return_value=(0, "ok\n", "")):
            self.m.run_or_fail(
                ["docker", "compose", "ps"], cwd=Path("/"), env={}, label="x"
            )

    def test_run_or_fail_failure_raises(self) -> None:
        with (
            patch.object(self.m, "run_cmd", return_value=(9, "", "boom\n")),
            self.assertRaises(RuntimeError) as ctx,
        ):
            self.m.run_or_fail(
                ["docker", "compose", "pull"], cwd=Path("/"), env={}, label="pull"
            )
        self.assertIn("pull failed", str(ctx.exception))

    def test_main_short_circuits_when_lock_exists(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            lock_dir = Path(td) / "locks"
            lock_dir.mkdir(parents=True, exist_ok=True)
            lock_key = "abc123"
            (lock_dir / f"{lock_key}.lock").write_text("ok\n", encoding="utf-8")

            argv = [
                "pull.py",
                "--chdir",
                td,
                "--project",
                "p",
                "--compose-files",
                "-f a.yml -f b.yml",
                "--lock-dir",
                str(lock_dir),
                "--lock-key",
                lock_key,
            ]

            with (
                patch.object(sys, "argv", argv),
                patch.object(self.m, "run_or_fail") as rof_mock,
                patch.object(self.m, "has_buildable_services") as hbs_mock,
            ):
                rc = self.m.main()

            self.assertEqual(rc, 0)
            rof_mock.assert_not_called()
            hbs_mock.assert_not_called()

    def test_main_runs_build_and_pull_and_writes_lock(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            chdir = Path(td) / "instance"
            chdir.mkdir(parents=True, exist_ok=True)

            lock_dir = Path(td) / "locks"
            lock_key = "k1"

            argv = [
                "pull.py",
                "--chdir",
                str(chdir),
                "--project",
                "p",
                "--compose-files",
                "-f a.yml -f b.yml",
                "--env-file",
                "/x/.env",
                "--lock-dir",
                str(lock_dir),
                "--lock-key",
                lock_key,
                "--ignore-buildable",
            ]

            base_cmd = [
                "docker",
                "compose",
                "-p",
                "p",
                "-f",
                "a.yml",
                "-f",
                "b.yml",
                "--env-file",
                "/x/.env",
            ]

            calls: list[list[str]] = []

            def fake_run_cmd(
                cmd: list[str], *, cwd: Path, env: dict[str, str]
            ) -> tuple[int, str, str]:
                calls.append(cmd)
                if cmd[-2:] == ["pull", "--help"]:
                    return 0, "Usage:\n  --ignore-buildable\n", ""
                return 0, "", ""

            fallback_calls: list[list[str]] = []

            def fake_run_or_fail(
                cmd: list[str], *, cwd: Path, env: dict[str, str], label: str
            ) -> None:
                fallback_calls.append(cmd)

            with (
                patch.object(sys, "argv", argv),
                patch.object(self.m, "has_buildable_services", return_value=True),
                patch.object(self.m, "run_cmd", side_effect=fake_run_cmd),
                patch.object(self.m, "run_streamed", side_effect=fake_run_cmd),
                patch.object(self.m, "base_compose_cmd", return_value=base_cmd),
                patch.object(self.m, "run_or_fail", side_effect=fake_run_or_fail),
            ):
                rc = self.m.main()

            self.assertEqual(rc, 0)
            self.assertTrue(
                (lock_dir / f"{lock_key}.lock").exists(),
                "lock file should be written on success",
            )

            self.assertEqual(calls[0], [*base_cmd, "build", "--pull"])
            self.assertEqual(calls[1], [*base_cmd, "pull", "--help"])
            self.assertEqual(calls[2], [*base_cmd, "config"])
            self.assertEqual(calls[3], [*base_cmd, "pull", "--ignore-buildable"])
            self.assertEqual(fallback_calls, [])

    def test_main_falls_back_to_plain_build_when_build_pull_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            chdir = Path(td) / "instance"
            chdir.mkdir(parents=True, exist_ok=True)

            lock_dir = Path(td) / "locks"
            lock_key = "kfb"

            argv = [
                "pull.py",
                "--chdir",
                str(chdir),
                "--project",
                "p",
                "--compose-files",
                "-f a.yml",
                "--lock-dir",
                str(lock_dir),
                "--lock-key",
                lock_key,
            ]

            base_cmd = ["docker", "compose", "-p", "p", "-f", "a.yml"]

            def fake_run_cmd(
                cmd: list[str], *, cwd: Path, env: dict[str, str]
            ) -> tuple[int, str, str]:
                if cmd[-2:] == ["build", "--pull"]:
                    return 1, "", "build --pull failed\n"
                return 0, "", ""

            fallback_calls: list[list[str]] = []

            def fake_run_or_fail(
                cmd: list[str], *, cwd: Path, env: dict[str, str], label: str
            ) -> None:
                fallback_calls.append(cmd)

            with (
                patch.object(sys, "argv", argv),
                patch.object(self.m, "has_buildable_services", return_value=True),
                patch.object(self.m, "run_cmd", side_effect=fake_run_cmd),
                patch.object(self.m, "run_streamed", side_effect=fake_run_cmd),
                patch.object(self.m, "base_compose_cmd", return_value=base_cmd),
                patch.object(self.m, "run_or_fail", side_effect=fake_run_or_fail),
                patch.object(self.m, "daemon_pid", return_value="4242"),
            ):
                rc = self.m.main()

            self.assertEqual(rc, 0)
            self.assertEqual(fallback_calls, [[*base_cmd, "build"]])

    def _main_with_failing(
        self, failing: list[str], stderr: str, pids: list[str | None]
    ) -> tuple[int, list[list[str]], bool]:
        """
        Args:
            failing: argv tail of the compose command that fails.
            stderr: what the failing command writes.
            pids: successive ``daemon_pid`` answers.

        Returns:
            Exit code, fallback build calls, whether the lock was written.
        """
        with tempfile.TemporaryDirectory() as td:
            lock_dir = Path(td) / "locks"
            argv = [
                "pull.py",
                "--chdir",
                td,
                "--project",
                "p",
                "--compose-files",
                "-f a.yml",
                "--lock-dir",
                str(lock_dir),
                "--lock-key",
                "kdl",
            ]
            base_cmd = ["docker", "compose", "-p", "p", "-f", "a.yml"]

            def fake_run_cmd(
                cmd: list[str], *, cwd: Path, env: dict[str, str]
            ) -> tuple[int, str, str]:
                if cmd[-len(failing) :] == failing:
                    return 1, "", stderr
                if cmd[-2:] == ["config", "--images"]:
                    return 0, "image:1\n", ""
                return 0, "", ""

            fallback_calls: list[list[str]] = []

            def fake_run_or_fail(
                cmd: list[str], *, cwd: Path, env: dict[str, str], label: str
            ) -> None:
                fallback_calls.append(cmd)

            with (
                patch.object(sys, "argv", argv),
                patch.object(self.m, "has_buildable_services", return_value=True),
                patch.object(self.m, "run_cmd", side_effect=fake_run_cmd),
                patch.object(self.m, "run_streamed", side_effect=fake_run_cmd),
                patch.object(self.m, "base_compose_cmd", return_value=base_cmd),
                patch.object(self.m, "run_or_fail", side_effect=fake_run_or_fail),
                patch.object(self.m, "daemon_pid", side_effect=pids),
                patch("sys.stderr"),
            ):
                rc = self.m.cli()
            return rc, fallback_calls, (lock_dir / "kdl.lock").exists()

    def test_a_daemon_crash_under_build_pull_fails_instead_of_falling_back(
        self,
    ) -> None:
        rc, fallback_calls, locked = self._main_with_failing(
            ["build", "--pull"],
            "target worker: failed to receive status: rpc error: "
            "code = Unavailable desc = error reading from server: EOF\n",
            ["4242", "4242"],
        )
        self.assertEqual(rc, self.m.DAEMON_LOST_RC)
        self.assertEqual(fallback_calls, [])
        self.assertFalse(locked)

    def test_a_daemon_restart_is_caught_even_without_a_known_message(self) -> None:
        rc, fallback_calls, _locked = self._main_with_failing(
            ["build", "--pull"], "failed to solve: canceled\n", ["4242", "5151"]
        )
        self.assertEqual(rc, self.m.DAEMON_LOST_RC)
        self.assertEqual(fallback_calls, [])

    def test_a_real_build_error_still_falls_back_on_a_steady_daemon(self) -> None:
        rc, fallback_calls, locked = self._main_with_failing(
            ["build", "--pull"],
            "failed to solve: failed to resolve source metadata: toomanyrequests\n",
            ["4242", "4242"],
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(fallback_calls), 1)
        self.assertTrue(locked)

    def test_a_daemon_crash_under_pull_is_not_tolerated_as_images_present(
        self,
    ) -> None:
        rc, _fallback_calls, locked = self._main_with_failing(
            ["pull"],
            "Cannot connect to the Docker daemon at unix:///run/docker.sock\n",
            ["4242", "4242"],
        )
        self.assertEqual(rc, self.m.DAEMON_LOST_RC)
        self.assertFalse(locked)

    def test_a_failing_probe_after_a_build_error_still_falls_back(self) -> None:
        rc, fallback_calls, locked = self._main_with_failing(
            ["build", "--pull"],
            "failed to solve: failed to resolve source metadata: toomanyrequests\n",
            ["4242", None],
        )
        self.assertEqual(rc, 0)
        self.assertEqual(len(fallback_calls), 1)
        self.assertTrue(locked)

    def test_a_daemon_stopped_under_build_pull_fails_instead_of_falling_back(
        self,
    ) -> None:
        rc, fallback_calls, locked = self._main_with_failing(
            ["build", "--pull"], "failed to solve: canceled\n", ["4242", ""]
        )
        self.assertEqual(rc, self.m.DAEMON_LOST_RC)
        self.assertEqual(fallback_calls, [])
        self.assertFalse(locked)

    def test_a_lost_daemon_marker_counts_without_a_probe(self) -> None:
        rc, fallback_calls, locked = self._main_with_failing(
            ["build", "--pull"],
            "Cannot connect to the Docker daemon at unix:///run/docker.sock\n",
            [None, None],
        )
        self.assertEqual(rc, self.m.DAEMON_LOST_RC)
        self.assertEqual(fallback_calls, [])
        self.assertFalse(locked)

    def test_daemon_pid_is_unknown_without_systemd(self) -> None:
        with patch.object(self.m.shutil, "which", return_value=None):
            self.assertIsNone(self.m.daemon_pid(env={}))

    def test_daemon_pid_is_unknown_when_the_probe_fails(self) -> None:
        with (
            patch.object(self.m.shutil, "which", return_value="/usr/bin/systemctl"),
            patch.object(self.m, "run_cmd", return_value=(1, "", "bus error\n")),
        ):
            self.assertIsNone(self.m.daemon_pid(env={}))

    def test_daemon_pid_reads_the_main_pid_of_docker_service(self) -> None:
        with (
            patch.object(self.m.shutil, "which", return_value="/usr/bin/systemctl"),
            patch.object(self.m, "run_cmd", return_value=(0, "4242\n", "")),
        ):
            self.assertEqual(self.m.daemon_pid(env={}), "4242")

    def test_a_stopped_daemon_has_no_pid(self) -> None:
        with (
            patch.object(self.m.shutil, "which", return_value="/usr/bin/systemctl"),
            patch.object(self.m, "run_cmd", return_value=(0, "0\n", "")),
        ):
            self.assertEqual(self.m.daemon_pid(env={}), "")

    def test_main_pull_omits_ignore_buildable_when_not_supported(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            chdir = Path(td) / "instance"
            chdir.mkdir(parents=True, exist_ok=True)

            lock_dir = Path(td) / "locks"
            lock_key = "k2"

            argv = [
                "pull.py",
                "--chdir",
                str(chdir),
                "--project",
                "p",
                "--compose-files",
                "-f a.yml",
                "--lock-dir",
                str(lock_dir),
                "--lock-key",
                lock_key,
                "--ignore-buildable",
            ]

            base_cmd = ["docker", "compose", "-p", "p", "-f", "a.yml"]

            calls: list[list[str]] = []

            def fake_run_cmd(
                cmd: list[str], *, cwd: Path, env: dict[str, str]
            ) -> tuple[int, str, str]:
                calls.append(cmd)
                if cmd[-2:] == ["pull", "--help"]:
                    return 0, "Usage:\n", ""
                return 0, "", ""

            with (
                patch.object(sys, "argv", argv),
                patch.object(self.m, "has_buildable_services", return_value=False),
                patch.object(self.m, "run_cmd", side_effect=fake_run_cmd),
                patch.object(self.m, "run_streamed", side_effect=fake_run_cmd),
                patch.object(self.m, "base_compose_cmd", return_value=base_cmd),
            ):
                rc = self.m.main()

            self.assertEqual(rc, 0)
            self.assertEqual(calls[0], [*base_cmd, "pull", "--help"])
            self.assertEqual(calls[1], [*base_cmd, "config"])
            self.assertEqual(calls[2], [*base_cmd, "pull"])

    def test_main_tolerates_pull_failure_when_images_local(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            chdir = Path(td) / "instance"
            chdir.mkdir(parents=True, exist_ok=True)

            lock_dir = Path(td) / "locks"
            lock_key = "ktol"

            argv = [
                "pull.py",
                "--chdir",
                str(chdir),
                "--project",
                "p",
                "--compose-files",
                "-f a.yml",
                "--lock-dir",
                str(lock_dir),
                "--lock-key",
                lock_key,
            ]

            base_cmd = ["docker", "compose", "-p", "p", "-f", "a.yml"]

            def fake_run_cmd(
                cmd: list[str], *, cwd: Path, env: dict[str, str]
            ) -> tuple[int, str, str]:
                if cmd[-1] == "pull":
                    return 1, "", "pull failed\n"
                if cmd[-2:] == ["config", "--images"]:
                    return 0, "image:1\nimage:2\n", ""
                if cmd[:3] == ["docker", "image", "inspect"]:
                    return 0, "", ""
                return 0, "", ""

            with (
                patch.object(sys, "argv", argv),
                patch.object(self.m, "has_buildable_services", return_value=False),
                patch.object(self.m, "run_cmd", side_effect=fake_run_cmd),
                patch.object(self.m, "run_streamed", side_effect=fake_run_cmd),
                patch.object(self.m, "base_compose_cmd", return_value=base_cmd),
            ):
                rc = self.m.main()

            self.assertEqual(rc, 0)
            self.assertTrue(
                (lock_dir / f"{lock_key}.lock").exists(),
                "lock should still be written when pull fails but images are local",
            )

    def test_main_raises_when_pull_fails_and_images_missing(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            chdir = Path(td) / "instance"
            chdir.mkdir(parents=True, exist_ok=True)

            lock_dir = Path(td) / "locks"
            lock_key = "kmiss"

            argv = [
                "pull.py",
                "--chdir",
                str(chdir),
                "--project",
                "p",
                "--compose-files",
                "-f a.yml",
                "--lock-dir",
                str(lock_dir),
                "--lock-key",
                lock_key,
            ]

            base_cmd = ["docker", "compose", "-p", "p", "-f", "a.yml"]

            def fake_run_cmd(
                cmd: list[str], *, cwd: Path, env: dict[str, str]
            ) -> tuple[int, str, str]:
                if cmd[-1] == "pull":
                    return 1, "", "pull failed\n"
                if cmd[-2:] == ["config", "--images"]:
                    return 0, "image:1\n", ""
                if cmd[:3] == ["docker", "image", "inspect"]:
                    return 1, "", "no such image\n"
                return 0, "", ""

            with (
                patch.object(sys, "argv", argv),
                patch.object(self.m, "has_buildable_services", return_value=False),
                patch.object(self.m, "run_cmd", side_effect=fake_run_cmd),
                patch.object(self.m, "base_compose_cmd", return_value=base_cmd),
                self.assertRaises(RuntimeError) as ctx,
            ):
                self.m.main()
            self.assertIn("missing locally", str(ctx.exception))


BUILD_HANDLERS = (
    "🔨 Build compose",
    "🔨 Build the services queued for a lone recreate",
)
TARGETS = ["web", "worker"]
FAKE_COMPOSE = Path(__file__).parent / "fixtures" / "pull_compose.sh"


def _build_calls(name: str, pull_fails: bool) -> tuple[int, list[str]]:
    """
    Args:
        name: the name of a build handler of sys-svc-compose.
        pull_fails: whether the fake ``compose build --pull`` fails.

    Returns:
        The handler shell's exit code and the ``compose`` calls it made.
    """
    (handler,) = [
        handler
        for handler in load_yaml_any(
            str(PROJECT_ROOT / "roles/sys-svc-compose/handlers/compose.yml")
        )
        if handler["name"] == name
    ]
    env = Environment(
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    env.filters.update(CoreFilters().filters())
    script = env.from_string(handler["ansible.builtin.shell"]).render(
        compose_service_up_targets=TARGETS
    )
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "compose").symlink_to(FAKE_COMPOSE)
        log = Path(tmp) / "compose.log"
        run_env = {
            "PATH": f"{tmp}{os.pathsep}{os.environ['PATH']}",
            "STUB_LOG": str(log),
        }
        if pull_fails:
            run_env["STUB_PULL_FAILS"] = "1"
        result = subprocess.run(
            [handler["args"]["executable"], "-c", script],
            cwd=tmp,
            env=run_env,
            capture_output=True,
            text=True,
            check=False,
        )
        written = log.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
    return result.returncode, written.splitlines()


class TestBuildHandlersSharePullCache(unittest.TestCase):
    def test_build_handlers_build_with_pull_and_fall_back_like_pull_py(self) -> None:
        for name in BUILD_HANDLERS:
            with self.subTest(handler=name):
                code, calls = _build_calls(name, pull_fails=True)
                self.assertEqual(code, 0)
                self.assertEqual(len(calls), 2, calls)
                self.assertEqual(calls[0].split()[:2], ["build", "--pull"])
                self.assertEqual(calls[1].split(), ["build", *calls[0].split()[2:]])

    def test_a_successful_pull_build_builds_once(self) -> None:
        for name in BUILD_HANDLERS:
            with self.subTest(handler=name):
                code, calls = _build_calls(name, pull_fails=False)
                self.assertEqual(code, 0)
                self.assertEqual(
                    [call.split()[:2] for call in calls], [["build", "--pull"]]
                )

    def test_the_lone_recreate_builds_only_its_queued_services(self) -> None:
        _, calls = _build_calls(BUILD_HANDLERS[1], pull_fails=True)
        self.assertEqual(
            [call.split() for call in calls],
            [["build", "--pull", *TARGETS], ["build", *TARGETS]],
        )


class TestPullHandlerStopsOnALostDaemon(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.m = _load_module(
            "roles/sys-svc-compose/files/python/pull.py", "compose_pull_mod_rc"
        )
        handler = next(
            handler
            for handler in load_yaml_any(
                str(PROJECT_ROOT / "roles/sys-svc-compose/handlers/compose.yml")
            )
            if handler["name"] == "📥 compose pull"
        )
        env = Environment(undefined=StrictUndefined, autoescape=select_autoescape())
        env.tests["succeeded"] = lambda result: not result.get("failed", False)
        cls.until = staticmethod(env.compile_expression(handler["until"]))

    def test_a_lost_daemon_ends_the_retries(self) -> None:
        self.assertTrue(self.until(pull={"failed": True, "rc": self.m.DAEMON_LOST_RC}))

    def test_any_other_failure_is_retried(self) -> None:
        self.assertFalse(self.until(pull={"failed": True, "rc": 1}))

    def test_a_timeout_without_rc_is_retried(self) -> None:
        self.assertFalse(self.until(pull={"failed": True}))

    def test_success_ends_the_retries(self) -> None:
        self.assertTrue(self.until(pull={"failed": False, "rc": 0}))


if __name__ == "__main__":
    unittest.main()
