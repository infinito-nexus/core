from __future__ import annotations

from unittest import TestCase, main, mock

from plugins.lookup.guide_secrets import LookupModule
from utils.cache.files import PROJECT_ROOT


def looked_up(values: dict[str, str]) -> tuple[list[str], mock.Mock]:
    """
    Args:
        values: test value per placeholder of the replayed role.

    Returns:
        The lookup's answer for ``web-app-sample`` and the patched helper.
    """
    with mock.patch(
        "plugins.lookup.guide_secrets.guide_test_values", return_value=values
    ) as helper:
        return LookupModule().run(["web-app-sample"]), helper


class TestGuideSecretsLookup(TestCase):
    def test_pairs_come_sorted_from_the_role_directory(self) -> None:
        found, helper = looked_up({"<your-b-key>": "ci-b", "<your-a-key>": "ci-a"})
        self.assertEqual(found, ["<your-a-key>=ci-a,<your-b-key>=ci-b"])
        helper.assert_called_once_with(PROJECT_ROOT / "roles" / "web-app-sample")

    def test_a_role_that_asks_for_nothing_hands_over_an_empty_value(self) -> None:
        self.assertEqual(looked_up({})[0], [""])


if __name__ == "__main__":
    main()
