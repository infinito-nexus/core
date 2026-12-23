# covers: roles/*/meta/secrets.yml roles/*/meta/variants.yml
from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from utils.cache.files import PROJECT_ROOT
from utils.roles.guide_secrets import guide_secrets, guide_test_values
from utils.roles.mapping import ROLE_FILE_META_SECRETS, ROLE_FILE_META_VARIANTS

SCHEMA = """credentials:
  sample_api_key:
    description: Consent to send documents away.
    obtain_from: https://keys.example.org/new
    default: ""
  optional_key:
    description: Optional.
    default: ""
  generated:
    algorithm: alphanumeric
"""


class TestGuideSecrets(unittest.TestCase):
    def setUp(self) -> None:
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.role_dir = Path(directory.name) / "web-app-sample"
        (self.role_dir / "meta").mkdir(parents=True)

    def _write(self, rel: str, content: str) -> None:
        (self.role_dir / rel).write_text(content, encoding="utf-8")

    def test_only_a_marked_credential_is_asked_for(self) -> None:
        self._write(ROLE_FILE_META_SECRETS, SCHEMA)
        self.assertEqual(
            guide_secrets(self.role_dir),
            [
                {
                    "key": "sample_api_key",
                    "description": "Consent to send documents away",
                    "obtain_from": "https://keys.example.org/new",
                    "variable": "SAMPLE_API_KEY",
                    "placeholder": "<your-sample-api-key>",
                }
            ],
        )

    def test_a_role_without_a_schema_asks_for_nothing(self) -> None:
        self.assertEqual(guide_secrets(self.role_dir), [])
        self.assertEqual(guide_test_values(self.role_dir), {})

    def test_the_test_value_comes_from_the_first_variant_that_sets_it(self) -> None:
        self._write(ROLE_FILE_META_SECRETS, SCHEMA)
        self._write(
            ROLE_FILE_META_VARIANTS,
            "- services: {}\n"
            "- secrets: {credentials: {sample_api_key: ci-first}}\n"
            "- secrets: {credentials: {sample_api_key: ci-second}}\n",
        )
        self.assertEqual(
            guide_test_values(self.role_dir), {"<your-sample-api-key>": "ci-first"}
        )

    def test_a_marked_credential_no_variant_sets_is_refused(self) -> None:
        self._write(ROLE_FILE_META_SECRETS, SCHEMA)
        self._write(ROLE_FILE_META_VARIANTS, "- services: {}\n")
        with self.assertRaisesRegex(ValueError, "credentials.sample_api_key"):
            guide_test_values(self.role_dir)


class TestEveryRole(unittest.TestCase):
    def test_every_marked_credential_can_be_replayed(self) -> None:
        for role_dir in sorted((PROJECT_ROOT / "roles").iterdir()):
            asked = {secret["placeholder"] for secret in guide_secrets(role_dir)}
            values = guide_test_values(role_dir)
            with self.subTest(role=role_dir.name):
                self.assertEqual(set(values), asked)
                self.assertTrue(all(values.values()))


if __name__ == "__main__":
    unittest.main()
