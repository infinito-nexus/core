from __future__ import annotations

import subprocess
import tempfile
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import unittest


class Keyring:
    """A gpg home that lives as long as the test class using it.

    Args:
        test_class: the class whose clean-up stops the agent and removes the home.
    """

    def __init__(self, test_class: type[unittest.TestCase]) -> None:
        home = tempfile.TemporaryDirectory()
        self._home = home.name
        test_class.addClassCleanup(home.cleanup)
        test_class.addClassCleanup(
            subprocess.run,
            ["gpgconf", "--homedir", self._home, "--kill", "all"],
            check=False,
        )

    def gpg(self, *args: str) -> bytes:
        return subprocess.run(
            ["gpg", "--homedir", self._home, "--batch", "--quiet", *args],
            capture_output=True,
            check=True,
        ).stdout

    def make(self, user_id: str, algorithm: str) -> str:
        """
        Args:
            user_id: the owner written into the key.
            algorithm: a gpg algorithm name, such as ``ed25519``.

        Returns:
            the fingerprint gpg itself reports for the primary key.
        """
        self.gpg(
            "--passphrase", "", "--quick-generate-key", user_id, algorithm, "sign", "0"
        )
        listing = self.gpg("--with-colons", "--list-keys", user_id).decode()
        return next(
            line.split(":")[9]
            for line in listing.splitlines()
            if line.startswith("fpr:")
        )

    def export(self, *fingerprints: str) -> str:
        return self.gpg("--armor", "--export", *fingerprints).decode()
