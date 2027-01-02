import unittest

from passledger.config import load
from passledger.lint import findings

from utils.cache.files import read_text

from . import PROJECT_ROOT

MIRROR_BASELINE = PROJECT_ROOT / "tests" / "unit" / "mirror-baseline.txt"
MIRROR_BASELINE_CEILING = 261


class TestPassledgerLint(unittest.TestCase):
    def test_passledger_lint_is_clean(self) -> None:
        found = findings(load(PROJECT_ROOT))
        self.assertFalse(
            found,
            "passledger lint, configured in [tool.passledger] of pyproject.toml, "
            "reports:\n  " + "\n  ".join(found),
        )

    def test_the_mirror_baseline_only_shrinks(self) -> None:
        entries = [
            line
            for line in read_text(str(MIRROR_BASELINE)).splitlines()
            if line.strip()
        ]
        self.assertLessEqual(
            len(entries),
            MIRROR_BASELINE_CEILING,
            f"{MIRROR_BASELINE.relative_to(PROJECT_ROOT)} lists untested role "
            "scripts that predate the unit-test duty; write the mirrored test "
            "of a new script instead of listing it",
        )


if __name__ == "__main__":
    unittest.main()
