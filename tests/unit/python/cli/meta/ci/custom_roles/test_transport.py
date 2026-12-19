# covers: ansible.cfg meta/distros.yml
from __future__ import annotations

import json
import unittest

from cli.meta.ci.custom_roles.declaration import masks_of
from cli.meta.ci.custom_roles.transport import escape, recurs_in_escaped
from utils.cache.yaml import dump_yaml_str, load_yaml_str

ROLE = "web-app-cst-landing"
ROWS = [
    {
        "apps": ROLE,
        "variant": "0",
        "label": f'🧩🐳 {ROLE} "quoted" \\ {{x}}',
        "disable": "",
    },
    {"apps": "web-app-keycloak", "variant": "1", "label": "🌐 web-app-keycloak"},
]


def declared_masks() -> tuple[str, ...]:
    text = dump_yaml_str(
        {
            "applications": {
                ROLE: {
                    "custom": True,
                    "source": {
                        "url": "https://github.com/acme-private/landing",  # nocheck: url - fixture repository, never fetched
                        "version": "v7.3.1-hidden",
                        "path": f"roles/{ROLE}",
                    },
                }
            }
        }
    )
    return masks_of(load_yaml_str(text), own_owner="infinito-nexus")


class TestEscape(unittest.TestCase):
    def test_a_repository_named_inside_its_role_name_never_reaches_the_output(self):
        masks = declared_masks()
        self.assertIn("landing", masks)
        text = escape(ROWS)
        self.assertEqual(ROWS, json.loads(text))
        for mask in masks:
            self.assertNotIn(mask, text)

    def test_an_empty_matrix_stays_the_empty_list_the_deploy_guard_compares(self):
        self.assertEqual("[]", escape([]))

    def test_a_scalar_without_an_escaped_form_is_refused(self):
        for row in ({"id": 1}, {"clone": True}, {"engine": None}):
            with self.subTest(row=row), self.assertRaises(TypeError):
                escape([row])


class TestRecursInEscaped(unittest.TestCase):
    def test_every_piece_of_an_escaped_output_is_flagged(self):
        text = escape(ROWS)
        unflagged = [
            text[start : start + length]
            for length in range(1, 13)
            for start in range(len(text) - length + 1)
            if not recurs_in_escaped(text[start : start + length])
        ]
        self.assertEqual(unflagged, [])

    def test_a_value_flagged_only_through_a_form_the_runner_masks_too(self):
        for mask in ("\x01", chr(0x2028), "kMz", " 7", "x\n  00", "z&+X0061\\u"):
            with self.subTest(mask=mask):
                self.assertTrue(recurs_in_escaped(mask))

    def test_the_declared_sources_are_not_flagged(self):
        for mask in (
            *declared_masks(),
            "a" * 40,
            "20241201",
            "deadbeef",
            "x",
            "two",
            "CAFE",
        ):
            with self.subTest(mask=mask):
                self.assertFalse(recurs_in_escaped(mask))


if __name__ == "__main__":
    unittest.main()
