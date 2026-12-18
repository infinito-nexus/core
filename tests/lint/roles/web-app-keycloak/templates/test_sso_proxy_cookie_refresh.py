from __future__ import annotations

import importlib
import unittest

_unit = importlib.import_module(
    "tests.unit.python.roles.web-app-keycloak.templates.test_sso_proxy_cookie_refresh"
)
SERVICES = _unit.SERVICES
_lifetimes_not_outlived = _unit._lifetimes_not_outlived


class TestSsoProxyCookieRefresh(unittest.TestCase):
    def test_the_shipped_value_is_shorter_than_both_session_lifetimes(self) -> None:
        shipped = SERVICES["sso_proxy"]["cookie_refresh"]

        self.assertEqual(_lifetimes_not_outlived(shipped), [])

    def test_a_value_at_the_idle_timeout_fails_the_check(self) -> None:
        self.assertEqual(_lifetimes_not_outlived("30m"), ["ssoSessionIdleTimeout"])


if __name__ == "__main__":
    unittest.main()
