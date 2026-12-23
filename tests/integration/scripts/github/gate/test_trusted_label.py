from __future__ import annotations

import subprocess
import unittest

from utils.cache.files import PROJECT_ROOT

SCRIPT = PROJECT_ROOT / "scripts" / "github" / "gate" / "trusted_label.sh"
TRUSTED = "🛡️ Trusted"


def _opens(action: str, label: str) -> bool:
    done = subprocess.run(
        ["bash", str(SCRIPT)],
        env={
            "PATH": "/usr/bin:/bin",
            "EVENT_ACTION": action,
            "EVENT_LABEL": label,
            "PR_NUMBER": "7",
            "HEAD_SHA": "a" * 40,
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return done.returncode == 0


class TestTrustedLabel(unittest.TestCase):
    def test_the_label_releases_the_commit_it_was_set_on(self) -> None:
        self.assertTrue(_opens("labeled", TRUSTED))

    def test_a_later_push_is_not_released_by_a_label_that_stayed(self) -> None:
        for action in ("synchronize", "opened", "reopened", "unlabeled"):
            for label in ("", TRUSTED):
                with self.subTest(action=action, label=label):
                    self.assertFalse(_opens(action, label))

    def test_another_label_releases_nothing(self) -> None:
        for label in ("🧩 Subset", "🏃 Marathon", "Trusted"):
            with self.subTest(label=label):
                self.assertFalse(_opens("labeled", label))


if __name__ == "__main__":
    unittest.main()
