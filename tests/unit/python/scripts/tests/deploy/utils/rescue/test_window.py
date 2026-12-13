from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT, read_text

DEDICATED = PROJECT_ROOT / "scripts" / "tests" / "deploy" / "ci" / "dedicated.sh"


class DedicatedWiringTests(unittest.TestCase):
    def test_every_capture_runs_inside_the_window(self) -> None:  # nocheck: test.text-presence -- call-site lint: every container.py capture of dedicated.sh runs under the rescue window timeout  # fmt: skip
        text = read_text(str(DEDICATED))
        self.assertIn("utils/rescue/window.sh", text)
        self.assertIn("rescue_window 1500", text)
        self.assertIn("rescue_window 900", text)
        commands = text.replace("\\\n", " ").replace('"', "").splitlines()
        captures = [c for c in commands if "utils/diagnostics/container.py" in c]
        self.assertEqual(len(captures), 2, captures)
        for capture in captures:
            self.assertIn("timeout --foreground ${rescue_secs}", capture)
            self.assertIn("RESCUE_DEADLINE=${rescue_until}", capture)


if __name__ == "__main__":
    unittest.main()
