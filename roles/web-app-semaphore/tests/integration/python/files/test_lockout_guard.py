from __future__ import annotations

import importlib
import subprocess
import unittest

from ._script_shims import key_pair

_unit = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.test_lockout_guard"
)
inventory = _unit.inventory


def keygen_fingerprint(public):
    """Args:
    public: an OpenSSH public key line.

    Returns:
        Its ``SHA256:`` fingerprint as ``ssh-keygen -l`` prints it.
    """
    listed = subprocess.run(
        ["ssh-keygen", "-l", "-f", "-"],
        input=public,
        capture_output=True,
        text=True,
        check=True,
    )
    return listed.stdout.split()[1]


class LockoutGuardTests(unittest.TestCase):
    setUp = _unit.LockoutGuardTests.setUp
    refusal = _unit.LockoutGuardTests.refusal

    def test_a_missing_key_is_refused_by_its_fingerprint(self):
        message = self.refusal(inventory("root", [], "prohibit-password"))
        self.assertIn("users.root.authorized_keys lacks", message)
        self.assertIn(keygen_fingerprint(self.public), message)

    def test_negative_control_another_key_does_not_count(self):
        _other_private, other = key_pair()
        message = self.refusal(inventory("root", [other], "prohibit-password"))
        self.assertIn(keygen_fingerprint(self.public), message)
        self.assertNotIn(keygen_fingerprint(other), message)


if __name__ == "__main__":
    unittest.main()
