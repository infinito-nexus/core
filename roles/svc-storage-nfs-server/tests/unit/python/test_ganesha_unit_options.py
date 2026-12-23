"""Where the nfs-ganesha drop-in sends ganesha's log on every distro."""

from __future__ import annotations

import shlex
import unittest

from utils.cache.files import read_text

from . import PROJECT_ROOT

DROP_IN = (
    PROJECT_ROOT
    / "roles"
    / "svc-storage-nfs-server"
    / "files"
    / "nfs-ganesha-restart.conf"
)


def _service_settings() -> list[tuple[str, str]]:
    """Return the [Service] assignments of the drop-in in file order."""
    settings: list[tuple[str, str]] = []
    section = ""
    for raw in read_text(str(DROP_IN)).splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", ";")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1]
            continue
        if section == "Service" and "=" in line:
            key, value = line.split("=", 1)
            settings.append((key.strip(), value.strip()))
    return settings


def _options() -> list[str]:
    """Return the OPTIONS words the drop-in hands to ganesha.nfsd."""
    for key, value in _service_settings():
        if key != "Environment":
            continue
        for assignment in shlex.split(value):
            name, _, words = assignment.partition("=")
            if name == "OPTIONS":
                return shlex.split(words)
    return []


class TestGaneshaUnitOptions(unittest.TestCase):
    def test_ganesha_never_logs_to_an_unbounded_file(self):
        options = _options()
        offenders = [
            options[index + 1]
            for index, word in enumerate(options[:-1])
            if word == "-L" and options[index + 1].startswith("/")
        ]
        self.assertEqual(
            offenders,
            [],
            "the journal caps ganesha's log, a file under /var/log/ganesha grows "
            "without bound and filled the swarm runner disk in CI run 40625679270",
        )


if __name__ == "__main__":
    unittest.main()
