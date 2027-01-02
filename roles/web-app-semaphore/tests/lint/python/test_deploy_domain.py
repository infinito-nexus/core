from __future__ import annotations

import os
import re
import subprocess
import unittest

from utils.cache import ROLES_DIR

ROLE = ROLES_DIR / "web-app-semaphore"
SCRIPTS_DIR = ROLE / "files" / "shell" / "repository"
LIB = SCRIPTS_DIR / "lib.sh"
PRINT_PARSED = ROLE / "tests/integration/python/files/fixtures/print-parsed.sh"
BUILT = re.compile(r"\.ws-\$\{?WORKSPACE\b")


def parsed(script):
    """Args:
    script: a shell script of the repository template.

    Returns:
        The commands bash parses from it, printed back by bash without its
        comments, as the body of a function bash defines from the script
        and never runs.
    """
    return subprocess.run(
        ["bash", str(PRINT_PARSED), str(script)],
        env={"PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    ).stdout


class DeployDomainTests(unittest.TestCase):
    def test_no_script_but_lib_sh_builds_the_domain(self):
        builders = [
            path.name
            for path in sorted(SCRIPTS_DIR.glob("*.sh"))
            if path != LIB and BUILT.search(parsed(path))
        ]
        self.assertEqual(builders, [])


if __name__ == "__main__":
    unittest.main()
