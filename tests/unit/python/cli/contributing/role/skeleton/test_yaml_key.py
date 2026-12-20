# covers: cli/contributing/role/skeleton/render.py utils/cache/yaml.py
from __future__ import annotations

import unittest

from cli.contributing.role.skeleton import render as skeleton
from utils.cache.yaml import load_yaml_str


class TestYamlKey(unittest.TestCase):
    def test_every_name_reads_back_as_the_same_string_key(self):
        for name in (
            "skeleton-static",
            "null",
            "yes",
            "true",
            "1",
            "~",
            "a: b",
            "2020-99-99",
        ):
            with self.subTest(name=name):
                key = skeleton._yaml_key(name)
                self.assertEqual({name: 0}, load_yaml_str(f"{key}: 0"))

    def test_a_plain_name_stays_bare_for_the_line_based_lints(self):
        self.assertEqual("skeleton-static", skeleton._yaml_key("skeleton-static"))


if __name__ == "__main__":
    unittest.main()
