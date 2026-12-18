from unittest import TestCase, main

from utils.recovery import databases
from utils.recovery import docker as recovery_docker


class TestReplay(TestCase):
    def test_the_password_is_redacted_from_a_failure(self):
        with self.assertRaises(databases.RecoveryError) as raised:
            recovery_docker._run(["false", "--db-password", "s3cret"], secret="s3cret")
        self.assertNotIn("s3cret", str(raised.exception))
        self.assertIn("***", str(raised.exception))

    def test_a_password_echoed_on_stderr_is_redacted_too(self):
        with self.assertRaises(databases.RecoveryError) as raised:
            recovery_docker._run(
                ["sh", "-c", "cat >&2; exit 1"], secret="s3cret", stdin="s3cret\n"
            )
        self.assertNotIn("s3cret", str(raised.exception))
        self.assertIn("***", str(raised.exception))

    def test_negative_control_unredacted_stderr_is_shown(self):
        with self.assertRaises(databases.RecoveryError) as raised:
            recovery_docker._run(["sh", "-c", "cat >&2; exit 1"], stdin="s3cret\n")
        self.assertIn("s3cret", str(raised.exception))

    def test_stdin_reaches_the_command(self):
        self.assertEqual(recovery_docker._run(["cat"], stdin="s3cret\n"), "s3cret\n")


if __name__ == "__main__":
    main()
