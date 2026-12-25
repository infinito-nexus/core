from __future__ import annotations

import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "roles/web-app-presenton/files/shell/chromium.sh"
START = '. "$1"; exec printf "%s\\n" $CHROMIUM_FLAGS'


class TestChromium(unittest.TestCase):
    def test_the_image_start_script_passes_every_flag_whole(self) -> None:
        """Debian's start script reads the file and expands the flags unquoted."""
        result = subprocess.run(
            ["sh", "-eu", "-c", START, "chromium", str(SCRIPT)],
            env={"CHROMIUM_FLAGS": "--first --second"},
            capture_output=True,
            text=True,
            check=True,
        )
        flags = result.stdout.splitlines()
        self.assertEqual(flags[:2], ["--first", "--second"])
        self.assertGreater(len(flags), 2)
        self.assertEqual([flag for flag in flags if not flag.startswith("--")], [])


if __name__ == "__main__":
    unittest.main()
