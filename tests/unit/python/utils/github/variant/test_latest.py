# covers: utils/github/variant/latest.py
from __future__ import annotations

import unittest
import unittest.mock as mock

from utils.github.variant import baseline, latest

_TAGS = ("v1.0.0", "v1.1.0", "v2.0.0", "v2.1.0", "v3.0.0")

_UNCHANGED = {"postgres": {"image": "postgres", "version": "18"}}


class TestNewest(unittest.TestCase):
    def test_the_newest_release_wins_in_any_order(self) -> None:
        self.assertEqual(
            latest.newest(("v2.1.0", "v10.0.0", "v3.0.0"), {}), ("v10.0.0", ())
        )

    def test_a_broken_release_hands_over_to_the_next_one(self) -> None:
        self.assertEqual(
            latest.newest(_TAGS, {"v3.0.0": "red", "v1.0.0": "old"}),
            ("v2.1.0", (("v3.0.0", "red"),)),
        )

    def test_a_role_no_release_holds_has_none(self) -> None:
        self.assertEqual(latest.newest((), {}), ("", ()))

    def test_a_role_without_a_version_change_still_starts_at_the_newest(self) -> None:
        with (
            mock.patch.object(latest, "candidate_tags", return_value=_TAGS),
            mock.patch.object(latest, "tags_carrying", return_value=_TAGS[:-1]),
            mock.patch.object(
                latest, "broken_baselines", return_value={"v2.1.0": "red"}
            ),
            mock.patch.object(baseline, "load_yaml_any", return_value=_UNCHANGED),
            mock.patch.object(
                baseline, "services_in_tags", return_value={"v2.0.0": _UNCHANGED}
            ),
        ):
            found = latest.latest_baseline_of("web-app-unchanged", "compose")
        self.assertEqual(
            (found.tag, found.selections, found.skipped),
            ("v2.0.0", (), (("v2.1.0", "red"),)),
        )

    def test_only_a_latest_run_takes_the_newest_release(self) -> None:
        self.assertIs(latest.baselines_for("latest"), latest.latest_baseline_of)
        self.assertIs(latest.baselines_for("enabled"), baseline.baseline_of)


if __name__ == "__main__":
    unittest.main()
