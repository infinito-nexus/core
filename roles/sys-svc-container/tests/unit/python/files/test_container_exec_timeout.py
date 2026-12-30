from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from . import PROJECT_ROOT

CONTAINER_PY = (
    PROJECT_ROOT / "roles" / "sys-svc-container" / "files" / "python" / "container.py"
)

spec = importlib.util.spec_from_file_location("container_exec_timeout", CONTAINER_PY)
container = importlib.util.module_from_spec(spec)
assert spec.loader is not None
spec.loader.exec_module(container)


class TestParseExecTimeoutSeconds(unittest.TestCase):
    def test_units(self):
        self.assertEqual(container.parse_exec_timeout_seconds("45s"), 45)
        self.assertEqual(container.parse_exec_timeout_seconds("60min"), 3600)
        self.assertEqual(container.parse_exec_timeout_seconds("2h"), 7200)
        self.assertEqual(container.parse_exec_timeout_seconds("7d"), 604800)

    def test_bare_number_is_seconds(self):
        self.assertEqual(container.parse_exec_timeout_seconds("90"), 90)

    def test_invalid_raises(self):
        with self.assertRaises(ValueError):
            container.parse_exec_timeout_seconds("soon")


class TestExecTimeoutPrefix(unittest.TestCase):
    def test_unset_means_no_prefix(self):
        with patch.dict(container.os.environ, {}, clear=True):
            self.assertEqual(container.exec_timeout_prefix(), [])

    def test_zero_means_no_prefix(self):
        env = {"CONTAINER_EXEC_TIMEOUT": "0"}
        with patch.dict(container.os.environ, env, clear=True):
            self.assertEqual(container.exec_timeout_prefix(), [])

    def test_duration_builds_kill_prefix(self):
        env = {"CONTAINER_EXEC_TIMEOUT": "60min"}
        with patch.dict(container.os.environ, env, clear=True):
            self.assertEqual(
                container.exec_timeout_prefix(),
                ["timeout", "--foreground", "--kill-after=15", "3600"],
            )

    def test_week_default_builds_prefix(self):
        env = {"CONTAINER_EXEC_TIMEOUT": "7d"}
        with patch.dict(container.os.environ, env, clear=True):
            self.assertEqual(
                container.exec_timeout_prefix(),
                ["timeout", "--foreground", "--kill-after=15", "604800"],
            )

    def test_the_prefix_keeps_docker_in_the_callers_process_group(self):
        env = {"CONTAINER_EXEC_TIMEOUT": "60min"}
        with patch.dict(container.os.environ, env, clear=True):
            self.assertIn("--foreground", container.exec_timeout_prefix())


class TestMainExecDispatch(unittest.TestCase):
    def _run_main(self, argv, env, *, exhausted=False):
        calls = []

        def _capture(cmd, debug):
            calls.append(cmd)
            return 0

        with (
            patch.object(container.sys, "argv", ["container", *argv]),
            patch.dict(container.os.environ, env, clear=True),
            patch.object(container, "exec_docker", side_effect=_capture),
            patch.object(container, "stdin_exhausted", return_value=exhausted),
        ):
            rc = container.main()
        self.assertEqual(rc, 0)
        self.assertEqual(len(calls), 1)
        return calls[0]

    def test_exec_gets_timeout_prefix(self):
        cmd = self._run_main(
            ["exec", "-i", "c1", "ls"], {"CONTAINER_EXEC_TIMEOUT": "60min"}
        )
        self.assertEqual(
            cmd,
            [
                "timeout",
                "--foreground",
                "--kill-after=15",
                "3600",
                "docker",
                "exec",
                "-i",
                "c1",
                "ls",
            ],
        )

    def test_exec_without_env_is_plain_passthrough(self):
        cmd = self._run_main(["exec", "c1", "ls"], {})
        self.assertEqual(cmd, ["docker", "exec", "c1", "ls"])

    def test_other_subcommands_never_get_the_prefix(self):
        cmd = self._run_main(["ps", "-a"], {"CONTAINER_EXEC_TIMEOUT": "60min"})
        self.assertEqual(cmd, ["docker", "ps", "-a"])

    def test_an_exhausted_stdin_drops_the_interactive_flag(self):
        cmd = self._run_main(["exec", "-i", "c1", "cat"], {}, exhausted=True)
        self.assertEqual(cmd, ["docker", "exec", "c1", "cat"])

    def test_a_stdin_with_data_keeps_the_interactive_flag(self):
        cmd = self._run_main(["exec", "-i", "c1", "cat"], {}, exhausted=False)
        self.assertEqual(cmd, ["docker", "exec", "-i", "c1", "cat"])


class TestDropInteractive(unittest.TestCase):
    def test_short_and_long_flags_go(self):
        for flag in ("-i", "--interactive"):
            with self.subTest(flag=flag):
                self.assertEqual(
                    container.drop_interactive([flag, "c1", "cat"]), ["c1", "cat"]
                )

    def test_option_values_and_the_command_stay(self):
        args = ["-u", "-i", "-i", "-e", "A=1", "c1", "sh", "-i"]
        self.assertEqual(
            container.drop_interactive(args),
            ["-u", "-i", "-e", "A=1", "c1", "sh", "-i"],
        )

    def test_a_combined_tty_flag_stays(self):
        self.assertEqual(container.drop_interactive(["-it", "c1"]), ["-it", "c1"])


class TestStdinExhausted(unittest.TestCase):
    def _pipe(self, data: bytes, *, close_writer: bool) -> int:
        reader, writer = os.pipe()
        self.addCleanup(os.close, reader)
        os.write(writer, data)
        if close_writer:
            os.close(writer)
        else:
            self.addCleanup(os.close, writer)
        return reader

    def test_a_closed_empty_pipe_is_exhausted(self):
        self.assertTrue(container.stdin_exhausted(self._pipe(b"", close_writer=True)))

    def test_a_closed_pipe_with_data_is_not(self):
        fd = self._pipe(b"payload", close_writer=True)
        self.assertFalse(container.stdin_exhausted(fd))

    def test_an_open_pipe_is_not(self):
        self.assertFalse(container.stdin_exhausted(self._pipe(b"", close_writer=False)))

    def test_dev_null_is_exhausted(self):
        with Path(os.devnull).open("rb") as handle:
            self.assertTrue(container.stdin_exhausted(handle.fileno()))

    def test_a_procfs_file_reporting_size_zero_is_not(self):
        with Path("/proc/self/stat").open("rb") as handle:
            self.assertEqual(os.fstat(handle.fileno()).st_size, 0)
            self.assertFalse(container.stdin_exhausted(handle.fileno()))

    def test_a_regular_file_is_exhausted_only_at_its_end(self):
        with tempfile.TemporaryFile() as handle:
            fd = handle.fileno()
            self.assertTrue(container.stdin_exhausted(fd))
            os.write(fd, b"payload")
            os.lseek(fd, 0, os.SEEK_SET)
            self.assertFalse(container.stdin_exhausted(fd))

    def test_a_closed_descriptor_is_exhausted(self):
        reader, writer = os.pipe()
        os.close(reader)
        os.close(writer)
        self.assertTrue(container.stdin_exhausted(reader))


if __name__ == "__main__":
    unittest.main()
