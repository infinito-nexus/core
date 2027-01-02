# covers: ansible.cfg default.env meta/categories.yml meta/distros.yml
from __future__ import annotations

import os
import unittest
import unittest.mock as mock

from cli.meta.ci import storage
from tests.utils.ci.sized_roles import size_roles


class TestStorage(unittest.TestCase):
    def setUp(self) -> None:
        size_roles(
            self,
            {
                "web-app-small": "2GB",
                "web-app-exact": "60GB",
                "web-app-big": "80GB",
                "web-app-bytes": 8_547_706_509,
                "web-app-huge": 100_000_000_000,
            },
        )

    def test_every_role_above_the_limit_is_named_with_its_demand(self) -> None:
        self.assertEqual(
            storage.dropped("web-app-small web-app-huge web-app-exact web-app-big"),
            {"web-app-huge": "100 GB", "web-app-big": "80 GB"},
        )

    def test_a_demand_in_bytes_is_no_demand_in_gigabytes(self) -> None:
        self.assertEqual(storage.dropped("web-app-bytes"), {})

    def test_pinned_axes_do_not_hide_a_role(self) -> None:
        self.assertEqual(
            storage.dropped("web-app-big#0,2@swarm+tor"), {"web-app-big": "80 GB"}
        )

    def test_a_name_without_a_role_folder_is_not_a_dropped_role(self) -> None:
        self.assertEqual(storage.dropped("web-app-gone __ALL__"), {})

    def test_only_a_hosted_runner_limits_the_storage(self) -> None:
        for elsewhere in ({"ACT": "true"}, {"GITHUB_ACTIONS": ""}):
            with self.subTest(elsewhere), mock.patch.dict(os.environ, elsewhere):
                self.assertEqual(storage.dropped("web-app-big"), {})

    def test_a_refusal_gives_the_demand_and_the_limit(self) -> None:
        with self.assertRaisesRegex(
            SystemExit, r"not deployed: web-app-big \(needs 80 GB\); .* 60 GB"
        ):
            storage.refuse("web-app-small web-app-big")

    def test_a_role_below_the_limit_passes(self) -> None:
        storage.refuse("web-app-small web-app-exact")


if __name__ == "__main__":
    unittest.main()
