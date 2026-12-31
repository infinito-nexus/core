from __future__ import annotations

import importlib.util
import sys
import unittest
from dataclasses import dataclass
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

MODULE_PATH = (
    PROJECT_ROOT
    / "roles/web-app-odoo/files/addons/auth_oauth_https/models/res_users.py"
)
CLAIMED = "Europe/Berlin"
BROWSER = "Pacific/Auckland"


@dataclass
class User:
    """Record double of res.users.

    Args:
        login: the login name.
        tz: the stored time zone, empty when none is stored.
        login_date: the latest sign-in, empty before the first one.
    """

    login: str
    tz: str = ""
    login_date: str = ""

    def with_user(self, _user):
        return self

    def sudo(self):
        return self


class UpstreamUsers:
    """The sign-in of Odoo 19, res.users._login in odoo/addons/base.

    Args:
        user: the only user of the database.
    """

    def __init__(self, user: User) -> None:
        self.user = user

    def sudo(self):
        return self

    def search(self, domain, **_options):
        return self.user if domain == ("login", "=", self.user.login) else User("")

    def _get_login_domain(self, login):
        return ("login", "=", login)

    def _get_login_order(self):
        return "name, login"

    def _login(self, credential, user_agent_env):
        if not self.user.tz or not self.user.login_date:
            self.user.tz = BROWSER
        self.user.login_date = "2026-12-28 12:00:00"
        return {"uid": 7, "auth_method": "oauth", "mfa": "default"}


def load_model() -> type:
    odoo = ModuleType("odoo")
    odoo.Command = SimpleNamespace()
    odoo.api = SimpleNamespace(model=lambda method: method)
    odoo.models = SimpleNamespace(Model=UpstreamUsers)
    exceptions = ModuleType("odoo.exceptions")
    exceptions.AccessDenied = type("AccessDenied", (Exception,), {})
    with patch.dict(sys.modules, {"odoo": odoo, "odoo.exceptions": exceptions}):
        spec = importlib.util.spec_from_file_location("oauth_res_users", MODULE_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module.ResUsersOAuthConfigurableUid


class TestTimeZoneAfterTheSignIn(unittest.TestCase):
    def _signed_in(self, user: User, kind: str) -> User:
        auth_info = load_model()(user)._login(
            {"login": user.login, "type": kind}, user_agent_env={}
        )
        self.assertEqual(7, auth_info["uid"])
        return user

    def test_the_first_single_sign_on_keeps_the_time_zone_of_the_claim(self) -> None:
        user = self._signed_in(User("biber", tz=CLAIMED), "oauth_token")

        self.assertEqual(CLAIMED, user.tz)

    def test_without_a_claim_the_browser_still_names_the_time_zone(self) -> None:
        user = self._signed_in(User("biber"), "oauth_token")

        self.assertEqual(BROWSER, user.tz)

    def test_a_sign_in_with_a_password_stays_as_odoo_does_it(self) -> None:
        user = self._signed_in(User("biber", tz=CLAIMED), "password")

        self.assertEqual(BROWSER, user.tz)


if __name__ == "__main__":
    unittest.main()
