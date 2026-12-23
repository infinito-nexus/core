# covers: roles/*/meta/secrets.yml roles/*/meta/variants.yml
from __future__ import annotations

import unittest

from utils.cache.files import PROJECT_ROOT
from utils.roles.guide_secrets import guide_secrets, guide_test_values


class TestEveryRole(unittest.TestCase):
    def test_every_marked_credential_can_be_replayed(self) -> None:
        for role_dir in sorted((PROJECT_ROOT / "roles").iterdir()):
            with self.subTest(role=role_dir.name):
                asked = {secret["placeholder"] for secret in guide_secrets(role_dir)}
                values = guide_test_values(role_dir)
                self.assertEqual(set(values), asked)
                self.assertTrue(all(values.values()))


if __name__ == "__main__":
    unittest.main()
