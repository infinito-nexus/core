from __future__ import annotations

import subprocess
import unittest
from datetime import UTC, datetime

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.licensing.change_date import LICENSE_FILE, MARGIN, in_time, read


def _git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args], cwd=PROJECT_ROOT, capture_output=True, text=True, check=False
    )


class TestLicenseChangeDate(unittest.TestCase):
    def test_license_carries_the_date_of_its_last_stamp(self) -> None:
        if _git("rev-parse", "--is-shallow-repository").stdout.strip() != "false":
            self.skipTest("needs the full git history of LICENSE.md")
        if _git("status", "--porcelain", "--", str(LICENSE_FILE)).stdout.strip():
            changed = datetime.now(UTC)
        else:
            stamped = _git("log", "-1", "--format=%aI", "--", str(LICENSE_FILE))
            changed = datetime.fromisoformat(stamped.stdout.strip()).astimezone(UTC)
        declared = read(read_text(str(PROJECT_ROOT / LICENSE_FILE)))
        self.assertTrue(
            in_time(declared, changed),
            f"LICENSE.md names {declared} but changed at {changed}: "
            f"the date may be {MARGIN} behind, never ahead; "
            "run: python3 -m utils.licensing.change_date",
        )


if __name__ == "__main__":
    unittest.main()
