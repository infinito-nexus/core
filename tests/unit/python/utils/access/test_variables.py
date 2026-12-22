from __future__ import annotations

import unittest

from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.access.variables import rendered


def templar() -> Templar:
    return Templar(loader=DataLoader(), variables={"edge": "edge-1", "port": 16599})


class TestRendered(unittest.TestCase):
    def test_the_templar_renders_a_string_loaded_without_trust(self) -> None:
        self.assertEqual(rendered(templar(), "{{ edge }}"), "edge-1")

    def test_mappings_and_lists_are_rendered_at_every_depth(self) -> None:
        value = {"hosts": ["{{ edge }}", ("{{ port }}",)], "fixed": 1}
        self.assertEqual(
            rendered(templar(), value), {"hosts": ["edge-1", [16599]], "fixed": 1}
        )

    def test_without_a_templar_every_value_stays_as_it_is(self) -> None:
        value = {"hosts": ["{{ edge }}"], "fixed": 1}
        self.assertEqual(rendered(None, value), value)

    def test_a_string_without_jinja_never_reaches_the_templar(self) -> None:
        self.assertEqual(rendered(object(), "edge-1"), "edge-1")


if __name__ == "__main__":
    unittest.main()
