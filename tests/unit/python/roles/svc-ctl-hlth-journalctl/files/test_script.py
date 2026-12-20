import contextlib
import importlib.util
import io
import json
import unittest
from unittest.mock import patch

from utils import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/svc-ctl-hlth-journalctl/files/python/script.py"
_SPEC = importlib.util.spec_from_file_location("svc_ctl_hlth_journalctl_script", SCRIPT)
script = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(script)

STDERR_MESSAGE = "journalctl: unrecognized option '--output-fields'\n"


class _Journal:
    def __init__(self, lines, returncode):
        self.stdout = iter(lines)
        self.returncode = returncode

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


APP_ERROR = {
    "MESSAGE": "ERROR: pixelfed queue failed",
    "CONTAINER_ID": "0123456789ab",
    "SYSLOG_IDENTIFIER": "pixelfed",
    "_SYSTEMD_UNIT": "docker.service",
}
DAEMON_ERROR = {
    "MESSAGE": 'level=error msg="failed to start container"',
    "SYSLOG_IDENTIFIER": "dockerd",
    "_SYSTEMD_UNIT": "docker.service",
}
KERNEL_ERROR = {"MESSAGE": "EXT4-fs error (device sda1)", "SYSLOG_IDENTIFIER": "kernel"}
BINARY_ERROR = {
    "MESSAGE": list(b"I/O error \xff on disk"),
    "_SYSTEMD_UNIT": "smartd.service",
}
REPEATED_ERROR = {
    "MESSAGE": ["unit started", list(b"disk error \xff on sdb")],
    "_SYSTEMD_UNIT": "zfs-import.service",
}
SYSTEM_INFO = {
    "MESSAGE": "Started Daily apt download activities.",
    "_SYSTEMD_UNIT": "init.scope",
}


class TestHlthJournalctlScript(unittest.TestCase):
    def run_script(self, *entries, rc=0):
        """
        Args:
            entries: journal entries the fake prints, one JSON object per line.
            rc: exit code of the fake journalctl.

        Returns:
            Tuple of the exit code, the script output, and the journalctl arguments.
        """
        lines = [json.dumps(entry) + "\n" for entry in entries]
        argv = []

        def popen(command, *, stderr, **_):
            argv.extend(command)
            if rc:
                stderr.write(STDERR_MESSAGE)
            return _Journal(lines, rc)

        out = io.StringIO()
        with (
            patch.object(script.subprocess, "Popen", side_effect=popen),
            contextlib.redirect_stdout(out),
        ):
            code = script.main()
        return code, out.getvalue(), " ".join(argv)

    def test_reads_the_journal_as_json_with_the_source_fields(self):
        _, _, args = self.run_script(SYSTEM_INFO)
        self.assertIn("--output=json", args)
        self.assertIn(
            "--output-fields=MESSAGE,CONTAINER_ID,SYSLOG_IDENTIFIER,_SYSTEMD_UNIT",
            args,
        )

    def test_reads_every_field_in_full(self):
        _, _, args = self.run_script(SYSTEM_INFO)
        self.assertIn("--all", args.split())

    def test_a_repeated_message_field_is_joined_and_reported(self):
        code, output, _ = self.run_script(REPEATED_ERROR, DAEMON_ERROR)
        self.assertEqual(code, 1)
        self.assertIn("zfs-import.service: unit started disk error", output)
        self.assertIn('docker.service: level=error msg="failed to start', output)

    def test_an_application_error_from_a_container_is_ignored(self):
        code, _, _ = self.run_script(APP_ERROR, SYSTEM_INFO)
        self.assertEqual(code, 0)

    def test_a_docker_daemon_error_is_reported_with_its_unit(self):
        code, output, _ = self.run_script(APP_ERROR, DAEMON_ERROR)
        self.assertEqual(code, 1)
        self.assertIn(
            'docker.service: level=error msg="failed to start container"', output
        )
        self.assertNotIn("pixelfed queue failed", output)

    def test_an_entry_without_unit_is_named_by_its_identifier(self):
        code, output, _ = self.run_script(KERNEL_ERROR)
        self.assertEqual(code, 1)
        self.assertIn("kernel: EXT4-fs error (device sda1)", output)

    def test_a_non_utf8_message_is_decoded_and_reported(self):
        code, output, _ = self.run_script(BINARY_ERROR)
        self.assertEqual(code, 1)
        self.assertIn("smartd.service: I/O error", output)

    def test_many_container_errors_are_streamed_past_and_not_reported(self):
        container_lines = [
            {**APP_ERROR, "MESSAGE": f"ERROR: pixelfed request {n} failed"}
            for n in range(20000)
        ]
        code, output, _ = self.run_script(*container_lines, DAEMON_ERROR)
        self.assertEqual(code, 1)
        self.assertNotIn("pixelfed request", output)
        self.assertEqual(
            output.splitlines()[-1],
            'docker.service: level=error msg="failed to start container"',
        )
        self.assertEqual(len(output.splitlines()), 3)

    def test_a_journal_without_errors_passes(self):
        code, _, _ = self.run_script(SYSTEM_INFO)
        self.assertEqual(code, 0)

    def test_a_failing_journalctl_fails_the_check(self):
        code, output, _ = self.run_script(rc=1)
        self.assertEqual(code, 2)
        self.assertIn("journalctl failed with exit code 1", output)
        self.assertIn("unrecognized option '--output-fields'", output)


if __name__ == "__main__":
    unittest.main()
