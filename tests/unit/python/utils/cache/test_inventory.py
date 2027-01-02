# covers: ansible.cfg utils/cache/inventory.py
from __future__ import annotations

import unittest
import unittest.mock as mock

from ansible.errors import AnsibleError
from ansible.plugins.loader import lookup_loader

from utils.cache import inventory

REPOS = {"raw-example": {"upstream": "https://mirror.example.net/"}}


class TestConfigured(unittest.TestCase):
    def _configured(self, **run) -> tuple[dict, mock.Mock]:
        applications = mock.MagicMock()
        applications.run.configure_mock(**run)
        with mock.patch.object(lookup_loader, "get", return_value=applications):
            found = inventory.configured(None, None, {"DOMAIN": "x"}, "repos")
        return found, applications.run

    def test_only_the_cache_role_is_asked_for(self):
        found, run = self._configured(return_value=[{"repos": REPOS}])
        self.assertEqual(REPOS, found)
        run.assert_called_once_with([inventory.ROLE, None], variables={"DOMAIN": "x"})

    def test_no_section_of_the_inventory_is_empty(self):
        for role in (None, {}, {"repos": None}, {"repos": ["raw-example"]}, "text"):
            with self.subTest(role=role):
                self.assertEqual({}, self._configured(return_value=[role])[0])

    def test_a_host_without_the_configuration_is_empty(self):
        for error in (AnsibleError("no roles"), KeyError("DOMAIN"), TypeError("x")):
            with self.subTest(error=error):
                self.assertEqual({}, self._configured(side_effect=error)[0])


if __name__ == "__main__":
    unittest.main()
