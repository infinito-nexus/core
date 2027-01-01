# covers: roles/svc-bkp-kubernetes-2-local/files/shell/pod/replay/central/openldap.sh roles/svc-bkp-kubernetes-2-local/files/shell/pod/ask/openldap.sh roles/svc-bkp-kubernetes-2-local/tests/integration/python/files/shell/pod/openldap/fixtures/**
from __future__ import annotations

import subprocess
import unittest
from pathlib import Path

from utils import PROJECT_ROOT

PROGRAMS = PROJECT_ROOT / "roles/svc-bkp-kubernetes-2-local/files/shell/pod"
INSTANCE = Path(__file__).parent / "fixtures"
ENTRIES = "dn: dc=example\n"


class TestReplay(unittest.TestCase):
    def _run(self, *call: str, ends: int) -> tuple[int, str]:
        """
        Args:
            call: the program and its arguments.
            ends: the exit code of the program of the instance.

        Returns:
            How the call ends and what it says.
        """
        done = subprocess.run(
            ["/bin/bash", str(PROGRAMS / call[0]), *call[1:]],
            env={"PATH": "/usr/bin:/bin", "SCRIPTS": str(INSTANCE), "ENDS": str(ends)},
            input=ENTRIES,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return done.returncode, done.stdout

    def test_the_instance_loads_the_entries_under_the_new_name(self) -> None:
        for ends in (0, 3):
            with self.subTest(ends=ends):
                self.assertEqual(
                    (ends, f"load new checksum\n{ENTRIES}"),
                    self._run(
                        "replay/central/openldap.sh", "checksum", "new", ends=ends
                    ),
                )

    def test_the_instance_names_what_it_holds(self) -> None:
        for ends in (0, 3):
            with self.subTest(ends=ends):
                code, said = self._run("ask/openldap.sh", ends=ends)
                self.assertEqual(ends, code)
                self.assertEqual("end", said.splitlines()[-1])


if __name__ == "__main__":
    unittest.main()
