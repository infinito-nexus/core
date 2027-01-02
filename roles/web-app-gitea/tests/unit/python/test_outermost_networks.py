# covers: roles/web-app-gitea/filter_plugins/gitea_outermost_networks.py
from __future__ import annotations

import unittest
from importlib.util import module_from_spec, spec_from_file_location

from utils.cache.files import PROJECT_ROOT

FILTER = PROJECT_ROOT / "roles/web-app-gitea/filter_plugins/gitea_outermost_networks.py"


def _filter():
    spec = spec_from_file_location("gitea_outermost_networks", FILTER)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.gitea_outermost_networks


class TestOutermostNetworks(unittest.TestCase):
    def test_an_address_inside_a_listed_range_changes_nothing(self) -> None:
        listed = ["192.168.0.0/16", "fe80::/10", "203.0.113.7"]
        self.assertEqual(
            _filter()([*listed, "192.168.246.1", "fe80::42"]), _filter()(listed)
        )

    def test_an_address_outside_every_range_stays(self) -> None:
        self.assertEqual(
            _filter()(["192.168.0.0/16", "203.0.113.7", "2001:db8::7"]),
            ["192.168.0.0/16", "203.0.113.7/32", "2001:db8::7/128"],
        )

    def test_the_order_of_the_input_does_not_show(self) -> None:
        networks = ["fc00::/7", "203.0.113.9", "10.0.0.0/8", "203.0.113.7"]
        self.assertEqual(_filter()(networks), _filter()(networks[::-1]))

    def test_a_name_instead_of_an_address_fails(self) -> None:
        with self.assertRaises(ValueError):
            _filter()(["gitea"])


if __name__ == "__main__":
    unittest.main()
