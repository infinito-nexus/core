from __future__ import annotations

import unittest

from tests.integration.scripts.github.custom_roles.verify._checkout import Checkout
from utils.cache.files import read_text


class TestSwarmName(unittest.TestCase):
    def setUp(self) -> None:
        self.checkout = Checkout(self)
        self.env_file = self.checkout.base / "github_env"
        self.env_file.touch()

    def name(self, app_id: str):
        return self.checkout.run(
            "swarm_name.sh", APP_ID=app_id, GITHUB_ENV=str(self.env_file)
        )

    def written(self) -> str:
        return read_text(str(self.env_file))

    def test_an_application_id_names_the_swarm(self):
        self.assertEqual(0, self.name("web-app-notesexample").returncode)
        self.assertEqual("SWARM_NAME=web-app-notesexample\n", self.written())

    def test_an_id_that_would_add_variables_writes_nothing(self):
        for app_id in ("web-app-x\nBASH_ENV=/tmp/evil", "web-app-x BASH_ENV=1", ""):
            with self.subTest(app_id=app_id):
                self.assertEqual(1, self.name(app_id).returncode)
        self.assertEqual("", self.written())


if __name__ == "__main__":
    unittest.main()
