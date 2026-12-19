# covers: ansible.cfg meta/distros.yml
"""Unit tests for ``cli.administration.inventory.validate.loaders``."""

from __future__ import annotations

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from cli.administration.inventory.validate.loaders import (
    load_inventory_files,
    load_yaml_file,
    merged_variables,
)
from utils.cache.yaml import dump_yaml


class LoadersTestBase(unittest.TestCase):
    def setUp(self):
        self._tmp = TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)


class TestLoadYamlFile(LoadersTestBase, unittest.TestCase):
    def test_plain_yaml_is_parsed(self):
        path = self.tmp_path / "plain.yml"
        dump_yaml(str(path), {"applications": {"app1": {"key": "value"}}})
        data = load_yaml_file(path)
        self.assertEqual(data, {"applications": {"app1": {"key": "value"}}})

    def test_a_vaulted_value_loads_as_its_ciphertext(self):
        path = self.tmp_path / "vaulted.yml"
        path.write_text(
            "applications:\n"
            "  app1:\n"
            "    credentials:\n"
            "      api_key: !vault |\n"
            "        $ANSIBLE_VAULT;1.1;AES256\n"
            "        61626364656667686970716e\n"
            "users:\n"
            "  alice: {}\n",
            encoding="utf-8",
        )
        data = load_yaml_file(path)
        self.assertEqual(
            data["applications"]["app1"]["credentials"]["api_key"],
            "$ANSIBLE_VAULT;1.1;AES256\n61626364656667686970716e\n",
        )
        self.assertEqual(data["users"], {"alice": {}})

    def test_keys_after_a_vaulted_value_survive(self):
        path = self.tmp_path / "siblings.yml"
        path.write_text(
            "users:\n"
            "  administrator:\n"
            "    password: !vault |\n"
            "      $ANSIBLE_VAULT;1.1;AES256\n"
            "      61626364\n"
            "    email: admin@example.org\n"
            "  biber:\n"
            "    username: biber\n"
            "  carl:\n"
            "    tokens:\n"
            "      - !vault |\n"
            "        $ANSIBLE_VAULT;1.1;AES256\n"
            "        65666768\n"
            "applications:\n"
            "  app1:\n"
            "    credentials:\n"
            "      api_key: !vault |\n"
            "        $ANSIBLE_VAULT;1.1;AES256\n"
            "\n"
            "        65666768\n"
            "  app2: {}\n",
            encoding="utf-8",
        )
        data = load_yaml_file(path)
        self.assertEqual(
            data["users"],
            {
                "administrator": {
                    "password": "$ANSIBLE_VAULT;1.1;AES256\n61626364\n",
                    "email": "admin@example.org",
                },
                "biber": {"username": "biber"},
                "carl": {"tokens": ["$ANSIBLE_VAULT;1.1;AES256\n65666768\n"]},
            },
        )
        self.assertEqual(
            data["applications"],
            {
                "app1": {
                    "credentials": {
                        "api_key": "$ANSIBLE_VAULT;1.1;AES256\n\n65666768\n"
                    }
                },
                "app2": {},
            },
        )

    def test_missing_file_returns_none_and_warns(self):
        data = load_yaml_file(self.tmp_path / "does-not-exist.yml")
        self.assertIsNone(data)

    def test_invalid_yaml_returns_none(self):
        path = self.tmp_path / "broken.yml"
        path.write_text("key: : : invalid\n", encoding="utf-8")
        data = load_yaml_file(path)
        self.assertIsNone(data)


class TestMergedVariables(LoadersTestBase, unittest.TestCase):
    def test_a_later_file_replaces_a_top_level_key_whole(self):
        first = self.tmp_path / "first.yml"
        second = self.tmp_path / "second.yml"
        dump_yaml(str(first), {"users": {"alice": {}}, "TLS_ENABLED": True})
        dump_yaml(str(second), {"users": {"bob": {}}})
        self.assertEqual(
            merged_variables([first, second]),
            {"users": {"bob": {}}, "TLS_ENABLED": True},
        )

    def test_a_file_without_a_mapping_contributes_nothing(self):
        path = self.tmp_path / "list.yml"
        dump_yaml(str(path), ["a", "b"])
        self.assertEqual(merged_variables([path]), {})


class TestLoadInventoryFiles(LoadersTestBase, unittest.TestCase):
    def test_top_level_yml_with_applications_is_collected(self):
        path = self.tmp_path / "host.yml"
        dump_yaml(str(path), {"applications": {"app1": {"k": 1}}})
        result = load_inventory_files(self.tmp_path)
        self.assertIn(str(path), result)
        self.assertEqual(result[str(path)], {"app1": {"k": 1}})

    def test_yml_without_applications_is_ignored(self):
        dump_yaml(str(self.tmp_path / "noapp.yml"), {"users": {"alice": {}}})
        result = load_inventory_files(self.tmp_path)
        self.assertEqual(result, {})

    def test_recurses_into_vars_directories(self):
        host_vars = self.tmp_path / "host_vars"
        host_vars.mkdir()
        path = host_vars / "localhost.yml"
        dump_yaml(str(path), {"applications": {"app2": {"k": 2}}})
        result = load_inventory_files(self.tmp_path)
        self.assertIn(str(path), result)
        self.assertEqual(result[str(path)], {"app2": {"k": 2}})

    def test_empty_applications_block_is_skipped(self):
        dump_yaml(str(self.tmp_path / "empty.yml"), {"applications": {}})
        result = load_inventory_files(self.tmp_path)
        self.assertEqual(result, {})


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
