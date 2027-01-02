# covers: roles/svc-net-matterbridge/files/awk/hide_token.awk
from __future__ import annotations

import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT

FILTER = PROJECT_ROOT / "roles/svc-net-matterbridge/files/awk/hide_token.awk"


def logged(lines: list[str]) -> list[str]:
    """
    Args:
        lines: what the bridge writes.

    Returns:
        What reaches the log of the container.
    """
    return subprocess.run(
        ["awk", "-f", str(FILTER)],
        input="\n".join(lines),
        capture_output=True,
        text=True,
        check=True,
    ).stdout.splitlines()


class TestHideToken(unittest.TestCase):
    def test_no_part_of_a_token_reaches_the_log(self) -> None:
        for token in ("syt_c2VjcmV0", "two words", 'quo"ted Token: again'):
            with self.subTest(token):
                (line,) = logged([f"level=info msg=Token: {token}"])
                self.assertTrue(line.startswith("level=info msg=Token: "))
                self.assertNotIn(token, line)

    def test_every_other_line_stays_as_it_is(self) -> None:
        lines = ["level=info msg=connected", "", "level=error msg=token expired"]
        self.assertEqual(logged(lines), lines)


if __name__ == "__main__":
    unittest.main()
