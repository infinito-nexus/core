from __future__ import annotations

import importlib.util
import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

from utils.cache.files import PROJECT_ROOT

MODULE_PATH = (
    PROJECT_ROOT
    / "roles/web-app-odoo/files/addons/auth_presession_rotate/controllers/home.py"
)
ADMIN_UID = 2
REDIRECT = "/web/login/totp?redirect=/odoo"


class Session(dict):
    """Args:
        uid: the signed-in user id; None while a second factor is owed.
    """

    def __init__(self, uid: int | None = None):
        super().__init__()
        self.uid = uid
        self.should_rotate = False


class UpstreamHome:
    """Args:
        outcome: ``mfa`` holds the sign-in at the second factor, ``done``
            finishes it, ``wrong`` refuses the password.
    """

    outcome = "mfa"

    def web_login(self, redirect=None, **kw):
        request = sys.modules["odoo.http"].request
        request.params["login_success"] = False
        if self.outcome == "wrong":
            return "login form"
        request.session["pre_uid"] = ADMIN_UID
        if self.outcome == "done":
            request.session.uid = ADMIN_UID
            request.session.should_rotate = True
        request.params["login_success"] = True
        return REDIRECT


def load_home(request: SimpleNamespace):
    odoo = ModuleType("odoo")
    http = ModuleType("odoo.http")
    http.route = lambda *args, **kwargs: lambda method: method
    http.request = request
    odoo.http = http
    web_home = ModuleType("odoo.addons.web.controllers.home")
    web_home.Home = UpstreamHome
    modules = {
        "odoo": odoo,
        "odoo.http": http,
        "odoo.addons": ModuleType("odoo.addons"),
        "odoo.addons.web": ModuleType("odoo.addons.web"),
        "odoo.addons.web.controllers": ModuleType("odoo.addons.web.controllers"),
        "odoo.addons.web.controllers.home": web_home,
    }
    modules["odoo.addons.web.controllers"].home = web_home
    with patch.dict(sys.modules, modules):
        spec = importlib.util.spec_from_file_location("presession_home", MODULE_PATH)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


class TestPresessionRotation(unittest.TestCase):
    def sign_in(self, outcome: str) -> tuple[SimpleNamespace, object]:
        request = SimpleNamespace(session=Session(), params={})
        module = load_home(request)
        controller = type("Home", (module.Home,), {"outcome": outcome})()
        with patch.dict(sys.modules, {"odoo.http": SimpleNamespace(request=request)}):
            response = controller.web_login(redirect="/odoo")
        return request, response

    def test_a_sign_in_held_at_the_second_factor_stores_its_pre_session_under_a_fresh_id(
        self,
    ):
        request, response = self.sign_in("mfa")
        self.assertEqual(response, REDIRECT)
        self.assertIsNone(request.session.uid)
        self.assertTrue(
            request.session.should_rotate,
            "the pre-session must not keep the id the sign-in page handed out, "
            "which other replicas already cached as absent",
        )

    def test_a_finished_sign_in_still_rotates(self):
        request, _ = self.sign_in("done")
        self.assertTrue(request.session.should_rotate)

    def test_a_refused_password_keeps_the_session_id(self):
        request, response = self.sign_in("wrong")
        self.assertEqual(response, "login form")
        self.assertFalse(
            request.session.should_rotate,
            "the re-rendered form carries a CSRF token bound to the current id",
        )

    def test_upstream_alone_keeps_the_pre_session_id(self):
        request = SimpleNamespace(session=Session(), params={})
        with patch.dict(sys.modules, {"odoo.http": SimpleNamespace(request=request)}):
            UpstreamHome().web_login(redirect="/odoo")
        self.assertFalse(request.session.should_rotate)


if __name__ == "__main__":
    unittest.main()
