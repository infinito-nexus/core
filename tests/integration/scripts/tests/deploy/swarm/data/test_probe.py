from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from utils.cache.files import PROJECT_ROOT

PROBE = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "swarm" / "data" / "probe.sh"
STUB = Path(__file__).with_name("fixtures") / "ldapsearch_stub.sh"


def _marker(*, indexed: bool, held: str) -> list[str]:
    """Args:
        indexed: whether the directory finds its entries by object class.
        held: token of the marker the directory holds; the lab asks for "kept".

    Returns:
        What the lab learns about the marker.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "ldapsearch").symlink_to(STUB)
        (root / "sleep").symlink_to("/bin/true")
        secret = root / "secret.env"
        secret.write_text(
            "HOST=openldap\nPORT=389\nUSER=cn=administrator,dc=example,dc=org\n"
            "PASSWORD=stub\nBASE_DN=dc=example,dc=org\n",
            encoding="utf-8",
        )
        done = subprocess.run(
            ["sh", str(PROBE)],
            env={
                **os.environ,
                "PATH": f"{root}{os.pathsep}{os.environ['PATH']}",
                "STUB_INDEXED": str(indexed).lower(),
                "STUB_MARKER": held,
                "ENGINE": "openldap",
                "MODE": "marker-read",
                "ARG": "kept",
                "SECRET_FILE": str(secret),
            },
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    return [
        line.removeprefix("probe marker ")
        for line in done.stdout.splitlines()
        if line.startswith("probe marker ")
    ]


class TestDirectoryMarker(unittest.TestCase):
    def test_a_directory_that_finds_its_entries_holds_the_marker(self) -> None:
        self.assertEqual(_marker(indexed=True, held="kept"), ["found"])

    def test_the_marker_of_another_run_does_not_count(self) -> None:
        self.assertEqual(_marker(indexed=True, held="older"), ["missing"])

    def test_a_directory_without_its_index_has_lost_the_marker(self) -> None:
        self.assertEqual(_marker(indexed=False, held="kept"), ["missing"])


if __name__ == "__main__":
    unittest.main()
