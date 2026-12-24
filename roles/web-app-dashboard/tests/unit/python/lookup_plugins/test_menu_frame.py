from __future__ import annotations

import importlib.util
import unittest
import unittest.mock as mock

from utils.cache.files import PROJECT_ROOT

PLUGIN = (
    PROJECT_ROOT / "roles" / "web-app-dashboard" / "lookup_plugins" / "menu_frame.py"
)
ONION = "a" * 56 + ".onion"
CLEAR_PAGE = "dashboard.example.com"
ONION_PAGE = f"dashboard.{ONION}"
ROLE = "web-app-listmonk"
NEWSLETTER = "https://newsletter.example.com/subscription/form"
ONION_NEWSLETTER = f"http://newsletter.{ONION}/subscription/form"


def _module():
    spec = importlib.util.spec_from_file_location("menu_frame", PLUGIN)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


menu_frame = _module()


class _Lookups:
    """
    Args:
        enabled: what the ``config`` lookup reads for the dashboard service.
        handover: what the ``network_handover`` lookup answers.
    """

    def __init__(self, enabled: object, handover: bool) -> None:
        self.answers = {"config": enabled, "network_handover": handover}

    def get(self, name: str, **_options: object) -> mock.Mock:
        return mock.Mock(run=mock.Mock(return_value=[self.answers[name]]))


class TestMenuFrame(unittest.TestCase):
    def _frame(self, page: str, url: str, groups: list[str], lookups: _Lookups) -> bool:
        templar = mock.Mock(template=lambda value: value)
        plugin = menu_frame.LookupModule(loader=None, templar=templar)
        with (
            mock.patch.object(menu_frame, "lookup_loader", lookups),
            mock.patch("utils.roles.applications.dashboard.lookup_loader", lookups),
        ):
            return plugin.run(
                [ROLE, url], variables={"domain": page, "group_names": groups}
            )[0]

    def test_a_link_of_the_network_of_the_page_opens_in_the_frame(self) -> None:
        for page, url in ((CLEAR_PAGE, NEWSLETTER), (ONION_PAGE, ONION_NEWSLETTER)):
            for enabled in (True, "True"):
                with self.subTest(page=page, enabled=enabled):
                    lookups = _Lookups(enabled, False)
                    self.assertTrue(self._frame(page, url, [ROLE], lookups))

    def test_a_link_the_page_would_refuse_opens_outside(self) -> None:
        for url, handover in ((NEWSLETTER, False), (ONION_NEWSLETTER, True)):
            with self.subTest(url=url):
                lookups = _Lookups(True, handover)
                self.assertFalse(self._frame(ONION_PAGE, url, [ROLE], lookups))

    def test_a_role_without_a_dashboard_service_has_no_frame(self) -> None:
        for groups, enabled in (([ROLE], False), ([ROLE], "False"), ([], True)):
            with self.subTest(groups=groups, enabled=enabled):
                lookups = _Lookups(enabled, False)
                self.assertFalse(self._frame(CLEAR_PAGE, NEWSLETTER, groups, lookups))


if __name__ == "__main__":
    unittest.main()
